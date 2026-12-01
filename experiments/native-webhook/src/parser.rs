//! Fixed-path prototype for strict webhook extraction.
use serde::de::{self, DeserializeSeed, MapAccess, SeqAccess, Visitor};
use std::borrow::Cow;
use std::collections::{hash_map::RandomState, HashSet};
use std::fmt;

pub(super) const MAX_INPUT: usize = 65_536;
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

pub(super) fn extract(wire: &[u8], hasher: &RandomState) -> Option<Vec<u8>> {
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
