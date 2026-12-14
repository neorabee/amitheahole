"""
Try the OCR pipeline without running the server.

Usage:
    python test_ocr.py shot1.png [shot2.png ...] [--debug] [--app=whatsapp]

--app    auto (default) | whatsapp | instagram | imessage | sms | generic
--debug  saves <name>_debug.png so you can see what the code "sees":
         blue = left speaker, green = right speaker,
         orange = side was a GUESS, red = ignored text (header, receipts...)
"""
import sys

from PIL import Image

import ocr


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    debug = "--debug" in sys.argv
    app = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--app=")), "auto")
    if not args:
        print(__doc__)
        return

    images = [Image.open(p) for p in args]

    if debug:
        for path, img in zip(args, images):
            res = ocr.extract_image(img, app)
            out = ocr.draw_debug(img, res["lines"], res["dropped"], label=f"app: {res['stats']['app']}")
            out_path = path.rsplit(".", 1)[0] + "_debug.png"
            out.save(out_path)
            print(f"saved {out_path}  ({res['stats']})")

    result = ocr.build_conversation(images, app=app)
    print()
    for m in result["conversation"]:
        flag = "  (?)" if m["uncertain"] else ""
        print(f"[{m['id']:>2}] {m['speaker']:>5}: {m['text']}{flag}")
    print()
    print(result["metadata"])


if __name__ == "__main__":
    main()
