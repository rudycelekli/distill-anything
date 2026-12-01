use std::io::{self, BufWriter, Read, Write};

const PROTOCOL: &[u8] = b"distill-jsonl-v1\n";
const MAX_INPUT: usize = 65_536;
const MAX_WIRE: usize = 6 * MAX_INPUT + 4;
const MAX_FRAME: usize = 1_048_576;
const HEX: &[u8; 16] = b"0123456789abcdef";

fn python_strip_space(ch: char) -> bool {
    matches!(
        ch,
        '\u{0009}'..='\u{000d}'
            | '\u{001c}'..='\u{001f}'
            | '\u{0020}'
            | '\u{0085}'
            | '\u{00a0}'
            | '\u{1680}'
            | '\u{2000}'..='\u{200a}'
            | '\u{2028}'
            | '\u{2029}'
            | '\u{202f}'
            | '\u{205f}'
            | '\u{3000}'
    )
}

fn push_escape(out: &mut Vec<u8>, unit: u16) {
    out.extend_from_slice(b"\\u");
    for shift in [12, 8, 4, 0] {
        out.push(HEX[((unit >> shift) & 0xf) as usize]);
    }
}

fn normalized_json_string(out: &mut Vec<u8>, text: &str) {
    // Newline normalization changes only whitespace, so trimming first avoids
    // allocating an intermediate normalized string.
    let mut chars = text.trim_matches(python_strip_space).chars().peekable();
    out.push(b'"');
    while let Some(mut ch) = chars.next() {
        if ch == '\r' {
            if chars.peek() == Some(&'\n') {
                chars.next();
            }
            ch = '\n';
        }
        match ch {
            '"' => out.extend_from_slice(b"\\\""),
            '\\' => out.extend_from_slice(b"\\\\"),
            '\u{0008}' => out.extend_from_slice(b"\\b"),
            '\t' => out.extend_from_slice(b"\\t"),
            '\n' => out.extend_from_slice(b"\\n"),
            '\u{000c}' => out.extend_from_slice(b"\\f"),
            '\u{0020}'..='\u{007e}' => out.push(ch as u8),
            _ => {
                let mut utf16 = [0; 2];
                for &mut unit in ch.encode_utf16(&mut utf16) {
                    push_escape(out, unit);
                }
            }
        }
    }
    out.push(b'"');
}

struct Records<W> {
    out: W,
    line: Option<u64>,
    encoded: Vec<u8>,
}

impl<W: Write> Records<W> {
    fn new(out: W) -> Self {
        Self {
            out,
            line: Some(1),
            encoded: Vec::new(),
        }
    }

    fn record(&mut self, wire: &[u8]) -> io::Result<()> {
        let line = self
            .line
            .ok_or_else(|| io::Error::other("line number overflow"))?;
        self.line = line.checked_add(1);
        if wire.len() <= MAX_WIRE {
            if let Ok(text) = serde_json::from_slice::<String>(wire) {
                if text.len() <= MAX_INPUT {
                    self.encoded.clear();
                    write!(
                        self.encoded,
                        "{{\"fallback\":false,\"line\":{line},\"reason\":null,\"status\":\"ok\",\"value\":"
                    )?;
                    normalized_json_string(&mut self.encoded, &text);
                    self.encoded.extend_from_slice(b"}\n");
                    return self.out.write_all(&self.encoded);
                }
            }
        }
        // The Python driver owns refusal reasons for the full input contract.
        self.out.write_all(b"\n")
    }
}

fn framed(input: &mut impl Read, out: impl Write) -> io::Result<()> {
    let mut records = Records::new(out);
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
        for wire in payload.split_inclusive(|&byte| byte == b'\n') {
            records.record(wire)?;
        }
        records.out.flush()?;
    }
}

fn main() -> io::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let mut out = BufWriter::new(io::stdout().lock());
    match (args.next(), args.next()) {
        (Some(arg), None) if arg == "--framed" => framed(&mut io::stdin().lock(), out),
        (Some(arg), None) if arg == "--protocol-version" => {
            out.write_all(PROTOCOL)?;
            out.flush()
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

    fn wire_frames(payloads: &[&[u8]]) -> Cursor<Vec<u8>> {
        let mut wire = Vec::new();
        for payload in payloads {
            wire.extend_from_slice(&(payload.len() as u32).to_be_bytes());
            wire.extend_from_slice(payload);
        }
        wire.extend_from_slice(&0u32.to_be_bytes());
        Cursor::new(wire)
    }

    #[test]
    fn exact_python_json_encoding_and_strip() {
        let mut output = Vec::new();
        normalized_json_string(
            &mut output,
            "\u{1c}\u{2003}a\r\nb\rc\n\u{007f}🙂é\t\u{8}\u{c}\\\"\0\u{3000}",
        );
        assert_eq!(
            output,
            br#""a\nb\nc\n\u007f\ud83d\ude42\u00e9\t\b\f\\\"\u0000""#
        );
        let mut output = Vec::new();
        normalized_json_string(&mut output, "\u{180e}\u{feff}\u{0085}");
        assert_eq!(output, br#""\u180e\ufeff""#);
    }

    #[test]
    fn malformed_and_oversized_rows_defer_and_following_row_recovers() {
        let mut wire = b"\"  first  \"\r\n".to_vec();
        wire.extend_from_slice(b"{}\n\"\xff\"\n\"\\ud800\"\n");
        wire.extend_from_slice(&vec![b'x'; MAX_WIRE]);
        wire.extend_from_slice(b"\n\" next \"");
        let mut out = Vec::new();
        framed(&mut wire_frames(&[&wire]), &mut out).unwrap();
        assert_eq!(
            out,
            b"{\"fallback\":false,\"line\":1,\"reason\":null,\"status\":\"ok\",\"value\":\"first\"}\n\n\n\n\n{\"fallback\":false,\"line\":6,\"reason\":null,\"status\":\"ok\",\"value\":\"next\"}\n"
        );
    }

    #[test]
    fn frames_preserve_numbering_and_physical_line_boundaries() {
        let mut out = Vec::new();
        framed(&mut wire_frames(&[b"\"a\"\n", b"\n\"b\""]), &mut out).unwrap();
        assert_eq!(
            out,
            b"{\"fallback\":false,\"line\":1,\"reason\":null,\"status\":\"ok\",\"value\":\"a\"}\n\n{\"fallback\":false,\"line\":3,\"reason\":null,\"status\":\"ok\",\"value\":\"b\"}\n"
        );
    }

    #[test]
    fn rejects_truncated_and_oversized_frames() {
        for wire in [vec![0, 0, 0], vec![0, 0, 0, 2, b' ']] {
            let mut out = Vec::new();
            let error = framed(&mut Cursor::new(wire), &mut out).unwrap_err();
            assert_eq!(error.kind(), io::ErrorKind::UnexpectedEof);
            assert!(out.is_empty());
        }
        let mut out = Vec::new();
        let oversized_header = ((MAX_FRAME + 1) as u32).to_be_bytes();
        let error = framed(&mut Cursor::new(oversized_header), &mut out).unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::InvalidData);
        assert!(out.is_empty());
    }
}
