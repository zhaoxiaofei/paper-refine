// The in-flight serialization key for convert_docx_to_pdf.
//
// docx2pdf.sh resolves the input with realpath and writes the PDF next to the
// REAL file, so a lexical `<abs>.pdf` key misses the destination when the
// input is a symlink. The destination is also commonly a case-insensitive
// Windows/drvfs path, so the key is folded to lower case.
import { realpathSync } from 'node:fs';
import { basename, dirname, join } from 'node:path';

export function pdfKey(docxPath) {
  let real = String(docxPath);
  try {
    real = realpathSync(real);
  } catch {
    // The leaf usually does not exist yet (the destination PDF). A bare
    // realpath throws and the old fallback kept the LEXICAL spelling, so two
    // paths through a symlinked directory got different keys and were not
    // serialized (F17). Resolve the parent instead and rejoin the basename;
    // only a truly unresolvable parent keeps the lexical path.
    try {
      real = join(realpathSync(dirname(real)), basename(real));
    } catch {
      // Keep the lexical path if even the parent vanished.
    }
  }
  return real.replace(/\.docx$/i, '.pdf').toLowerCase();
}
