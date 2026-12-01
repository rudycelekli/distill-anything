//! Fixed-path prototype for strict webhook extraction.
use serde::de::{self, DeserializeSeed, MapAccess, SeqAccess, Visitor};
use std::borrow::Cow;
use std::collections::{hash_map::RandomState, HashSet};
use std::fmt;
use std::io::{self, BufWriter, Read, Write};

const PROTOCOL: &[u8] = b"distill-webhook-v1\n";
const MAX_INPUT: usize = 65_536;
const MAX_FRAME: usize = 1_048_576;
const MAX_DEPTH: usize = 64;
const PATH: &[&str] = &["payload", "pull_request", "base", "ref"];
const HEX: &[u8; 16] = b"0123456789abcdef";

fn normalize_ascii(text: &str) -> Option<Vec<u8>> {
    if !text.is_ascii() {
        return None;
    }
    let text = text.trim_matches(|ch: char| matches!(ch, '\t'..='\r' | '\u{1c}'..=' '));
    let mut output = Vec::with_capacity(text.len() + 3);
    output.push(b'"');
    for byte in text.bytes() {
        match byte {
            b'"' => output.extend_from_slice(b"\\\""),
            b'\\' => output.extend_from_slice(b"\\\\"),
            8 => output.extend_from_slice(b"\\b"),
            b'\t' => output.extend_from_slice(b"\\t"),
            b'\n' => output.extend_from_slice(b"\\n"),
            12 => output.extend_from_slice(b"\\f"),
            b'\r' => output.extend_from_slice(b"\\r"),
            0..=31 | 127 => {
                output.extend_from_slice(b"\\u00");
                output.push(HEX[(byte >> 4) as usize]);
                output.push(HEX[(byte & 15) as usize]);
            }
            _ => output.push(byte.to_ascii_lowercase()),
        }
    }
    output.extend_from_slice(b"\"\n");
    Some(output)
}

struct Key;

impl<'de> DeserializeSeed<'de> for Key {
    type Value = Cow<'de, str>;

    fn deserialize<D: de::Deserializer<'de>>(
        self,
        deserializer: D,
    ) -> Result<Self::Value, D::Error> {
        deserializer.deserialize_str(self)
    }
}

impl<'de> Visitor<'de> for Key {
    type Value = Cow<'de, str>;

    fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("a JSON object key")
    }

    fn visit_borrowed_str<E: de::Error>(self, value: &'de str) -> Result<Self::Value, E> {
        Ok(Cow::Borrowed(value))
    }

    fn visit_str<E: de::Error>(self, value: &str) -> Result<Self::Value, E> {
        Ok(Cow::Owned(value.to_owned()))
    }
}

struct Document<'a> {
    depth: usize,
    path: Option<usize>,
    hasher: &'a RandomState,
}

impl Document<'_> {
    fn child(&self, path: Option<usize>) -> Self {
        Self {
            depth: self.depth + 1,
            path,
            hasher: self.hasher,
        }
    }
}

impl<'de> DeserializeSeed<'de> for Document<'_> {
    type Value = Option<Vec<u8>>;

    fn deserialize<D: de::Deserializer<'de>>(
        self,
        deserializer: D,
    ) -> Result<Self::Value, D::Error> {
        // Validate children even when they are scalars or empty containers.
        if self.depth > MAX_DEPTH {
            return Err(de::Error::custom("JSON depth exceeds limit"));
        }
        deserializer.deserialize_any(self)
    }
}

impl<'de> Visitor<'de> for Document<'_> {
    type Value = Option<Vec<u8>>;

    fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("a bounded JSON value")
    }

    fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<Self::Value, M::Error> {
        let mut keys = HashSet::with_hasher(self.hasher.clone());
        let mut result = None;
        while let Some(key) = map.next_key_seed(Key)? {
            let child_path = self
                .path
                .filter(|&index| PATH.get(index).is_some_and(|name| *name == key))
                .map(|index| index + 1);
            if !keys.insert(key) {
                return Err(de::Error::custom("duplicate JSON key"));
            }
            let candidate = map.next_value_seed(self.child(child_path))?;
            if child_path.is_some() {
                result = candidate;
            }
        }
        Ok(result)
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut sequence: A) -> Result<Self::Value, A::Error> {
        // The fixed path uses object keys only. Every array still needs validation.
        while sequence.next_element_seed(self.child(None))?.is_some() {}
        Ok(None)
    }

    fn visit_str<E: de::Error>(self, value: &str) -> Result<Self::Value, E> {
        Ok(if self.path == Some(PATH.len()) {
            normalize_ascii(value)
        } else {
            None
        })
    }

    fn visit_f64<E: de::Error>(self, value: f64) -> Result<Self::Value, E> {
        // Leave extreme numbers to Python, including values near its overflow
        // rounding boundary. Their exact values are irrelevant to this path.
        if !value.is_finite() || value.abs() > 1e300 {
            return Err(de::Error::custom("number outside native range"));
        }
        Ok(None)
    }

    fn visit_i64<E: de::Error>(self, _: i64) -> Result<Self::Value, E> {
        Ok(None)
    }

    fn visit_u64<E: de::Error>(self, _: u64) -> Result<Self::Value, E> {
        Ok(None)
    }

    fn visit_bool<E: de::Error>(self, _: bool) -> Result<Self::Value, E> {
        Ok(None)
    }

    fn visit_unit<E: de::Error>(self) -> Result<Self::Value, E> {
        Ok(None)
    }
}

fn extract(wire: &[u8], hasher: &RandomState) -> Option<Vec<u8>> {
    // LF is framing. Any CR before it is still part of the caller's input
    // and therefore counts toward the Python UTF-8 byte budget.
    let wire = wire.strip_suffix(b"\n").unwrap_or(wire);
    if wire.len() > MAX_INPUT {
        return None;
    }
    let text = std::str::from_utf8(wire).ok()?;
    let mut parser = serde_json::Deserializer::from_str(text);
    let result = Document {
        depth: 0,
        path: Some(0),
        hasher,
    }
    .deserialize(&mut parser)
    .ok()?;
    parser.end().ok()?;
    result
}

fn framed(input: &mut impl Read, mut output: impl Write) -> io::Result<()> {
    let hasher = RandomState::new();
    let mut payload = Vec::new();
    loop {
        let mut header = [0; 4];
        input.read_exact(&mut header)?;
        let length = u32::from_be_bytes(header) as usize;
        if length == 0 {
            return Ok(());
        }
        if length > MAX_FRAME {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "frame exceeds byte limit",
            ));
        }
        payload.resize(length, 0);
        input.read_exact(&mut payload)?;
        for record in payload.split_inclusive(|&byte| byte == b'\n') {
            let result = extract(record, &hasher);
            output.write_all(result.as_deref().unwrap_or(b"\n"))?;
        }
        output.flush()?;
    }
}

fn main() -> io::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let mut output = BufWriter::new(io::stdout().lock());
    match (args.next(), args.next()) {
        (Some(arg), None) if arg == "--framed" => framed(&mut io::stdin().lock(), output),
        (Some(arg), None) if arg == "--protocol-version" => {
            output.write_all(PROTOCOL)?;
            output.flush()
        }
        _ => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "expected --framed or --protocol-version",
        )),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    fn row(text: &str) -> Vec<u8> {
        let mut wire = text.as_bytes().to_vec();
        wire.push(b'\n');
        wire
    }

    fn native(text: &str) -> Option<Vec<u8>> {
        extract(&row(text), &RandomState::new())
    }

    fn framed_bytes(payloads: &[&[u8]]) -> Cursor<Vec<u8>> {
        let mut wire = Vec::new();
        for payload in payloads {
            wire.extend_from_slice(&(payload.len() as u32).to_be_bytes());
            wire.extend_from_slice(payload);
        }
        wire.extend_from_slice(&0u32.to_be_bytes());
        Cursor::new(wire)
    }

    #[test]
    fn canonicalizes_ascii_trim_lower_and_escaping() {
        let result = native(
            r#"{"payload":{"pull\u005frequest":{"base":{"ref":"\u001c A/B\tC\u007f\u0000\\\"\u001f "}}},"meta":[true,null,-4,1.25]}"#,
        );
        assert_eq!(
            result.as_deref(),
            Some(&b"\"a/b\\tc\\u007f\\u0000\\\\\\\"\"\n"[..])
        );
        let empty = native(r#"{"payload":{"pull_request":{"base":{"ref":"\u001c\u001f \t"}}}}"#);
        assert_eq!(empty.as_deref(), Some(&b"\"\"\n"[..]));
    }

    #[test]
    fn validates_all_decoded_keys_even_after_the_selected_value() {
        for tail in [
            r#","x":1,"\u0078":2"#,
            r#","other":[{"z":0,"z":1}]"#,
            r#","other":{"\uD83D\uDE00":0,"😀":1}"#,
            r#","else":"\ud800""#,
        ] {
            let text =
                format!(r#"{{"payload":{{"pull_request":{{"base":{{"ref":"A"}}}}}}{tail}}}"#);
            assert_eq!(native(&text), None, "{text}");
        }
    }

    #[test]
    fn conservatively_defers_overflow_and_invalid_numeric_syntax() {
        for token in [
            "1e309",
            "-1e309",
            "NaN",
            "Infinity",
            "-Infinity",
            "01",
            "1.",
        ] {
            let text =
                format!(r#"{{"payload":{{"pull_request":{{"base":{{"ref":"A"}}}}}},"n":{token}}}"#);
            assert_eq!(native(&text), None, "{text}");
        }
        let valid = r#"{"payload":{"pull_request":{"base":{"ref":"A"}}},"n":[-1,18446744073709551615,1.25e2,1e-350]}"#;
        assert_eq!(native(valid).as_deref(), Some(&b"\"a\"\n"[..]));
    }

    #[test]
    fn accepts_depth_64_and_rejects_scalar_or_empty_child_at_65() {
        for leaf in ["[]", "0"] {
            let record = |depth: usize| {
                let open = "[".repeat(depth - 1);
                let close = "]".repeat(depth - 1);
                format!(
                    r#"{{"payload":{{"pull_request":{{"base":{{"ref":"A"}}}}}},"other":{open}{leaf}{close}}}"#
                )
            };
            assert_eq!(native(&record(64)).as_deref(), Some(&b"\"a\"\n"[..]));
            assert_eq!(native(&record(65)), None);
        }
    }

    #[test]
    fn defers_ineligible_values_and_oversize_utf8() {
        for text in [
            r#"{"payload":{"pull_request":{"base":{"ref":23}}}}"#,
            r#"{"payload":[{"pull_request":{"base":{"ref":"NO"}}}]}"#,
            r#"{"payload":{"pull_request":{"base":{"ref":"İ"}}}}"#,
            r#"{"payload":{"pull_request":{"base":{"ref":"\ud800"}}}}"#,
            r#"{"payload":{"pull_request":{"base":{"ref":"OK"}}}} false"#,
        ] {
            assert_eq!(native(text), None, "{text}");
        }
        let prefix = r#"{"payload":{"pull_request":{"base":{"ref":"A"}}},"z":""#;
        let suffix = "\"}";
        let room = MAX_INPUT - prefix.len() - suffix.len();
        let exact = format!("{prefix}{}{suffix}", "x".repeat(room));
        assert_eq!(native(&exact).as_deref(), Some(&b"\"a\"\n"[..]));
        assert_eq!(native(&format!("{exact}\r")), None);
        let exact_cr = format!("{prefix}{}{suffix}\r", "x".repeat(room - 1));
        assert_eq!(native(&exact_cr).as_deref(), Some(&b"\"a\"\n"[..]));
        let over = format!("{prefix}é{}{suffix}", "x".repeat(room - 1));
        assert_eq!(native(&over), None);
        assert_eq!(extract(b"\"\xff\"\n", &RandomState::new()), None);
    }

    #[test]
    fn framing_keeps_rows_in_order_and_rejects_protocol_errors() {
        let valid = row(r#"{"payload":{"pull_request":{"base":{"ref":" OK "}}}}"#);
        let mut input = framed_bytes(&[b"\n", &valid[..valid.len() - 1]]);
        let mut output = Vec::new();
        framed(&mut input, &mut output).unwrap();
        assert_eq!(output, b"\n\"ok\"\n");
        for malformed in [
            vec![0, 0, 0],
            vec![0, 0, 0, 2, b' '],
            ((MAX_FRAME + 1) as u32).to_be_bytes().to_vec(),
        ] {
            let mut output = Vec::new();
            assert!(framed(&mut Cursor::new(malformed), &mut output).is_err());
            assert!(output.is_empty());
        }
    }
}
