import CoreText
import Darwin
import Foundation

// Run from check_ui_text.py with characters from the product and font families used by Tk.
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
let arguments = Array(CommandLine.arguments.dropFirst())
guard arguments.count >= 2, let systemFont = CTFontCreateUIFontForLanguage(.system, 13, nil) else {
    fail("Expected sample text, the installed UI font families and a system font.")
}
let fonts = [systemFont] + arguments.dropFirst().map { CTFontCreateWithName($0 as CFString, 13, nil) }
let attribute = NSAttributedString.Key(kCTFontAttributeName as String)
for font in fonts {
    let sample = NSAttributedString(string: arguments[0], attributes: [attribute: font])
    let line = CTLineCreateWithAttributedString(sample as CFAttributedString)
    let runs = CTLineGetGlyphRuns(line) as! [CTRun]
    guard !runs.isEmpty else { fail("Core Text returned no glyph runs.") }
    for run in runs {
        let attributes = CTRunGetAttributes(run) as NSDictionary
        let resolved = attributes[kCTFontAttributeName as String] as! CTFont
        let name = CTFontCopyPostScriptName(resolved) as String
        var glyphs = [CGGlyph](repeating: 0, count: CTRunGetGlyphCount(run))
        CTRunGetGlyphs(run, CFRange(location: 0, length: 0), &glyphs)
        if glyphs.contains(0) || name.lowercased().contains("lastresort") {
            let range = CTRunGetStringRange(run)
            let text = (sample.string as NSString).substring(with: NSRange(location: range.location, length: range.length))
            fail("Missing glyph in \(name) for \(text)")
        }
    }
}
print("Core Text shaped the UI characters with the system font and each resolved Tk font family.")
