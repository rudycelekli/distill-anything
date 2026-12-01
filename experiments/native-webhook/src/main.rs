//! Fixed-path worker transport for strict webhook extraction.
mod parser;

use parser::extract;
#[cfg(test)]
use parser::MAX_INPUT;
use std::collections::hash_map::RandomState;
use std::io::{self, BufWriter, Read, Write};

const PROTOCOL: &[u8] = b"distill-webhook-v1\n";
const MAX_FRAME: usize = 1_048_576;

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
