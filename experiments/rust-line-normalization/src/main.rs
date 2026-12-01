use std::io::{self, BufRead, BufWriter, Write};

fn python_strip_space(ch: char) -> bool {
    ch.is_whitespace() || matches!(ch, '\u{1c}'..='\u{1f}')
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let input = io::stdin().lock();
    let mut output = BufWriter::new(io::stdout().lock());
    for (index, record) in input.lines().enumerate() {
        let text: String = serde_json::from_str(&record?)?;
        let normalized = text.replace("\r\n", "\n").replace('\r', "\n");
        write!(
            output,
            "{{\"fallback\":false,\"line\":{},\"reason\":null,\"status\":\"ok\",\"value\":",
            index + 1
        )?;
        serde_json::to_writer(&mut output, normalized.trim_matches(python_strip_space))?;
        output.write_all(b"}\n")?;
    }
    output.flush()?;
    Ok(())
}
