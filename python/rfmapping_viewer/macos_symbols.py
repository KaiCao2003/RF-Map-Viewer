"""System-provided SF Symbols for Tk controls on macOS."""

from rfmapping_viewer.tk_support import tk


def system_symbol(master, name: str, height: int):
    from AppKit import NSImage

    # Tk 9's nsimage resolves -as name through +[NSImage imageNamed:].
    # Register the AppKit symbol under an app-scoped name before Tk copies it.
    alias = f"RFMapViewer.symbol.{name}"
    image = NSImage.imageNamed_(alias)
    if image is None:
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None).copy()
        image.setName_(alias)
    if "nsimage" in master.tk.call("image", "types"):
        return tk.Image("nsimage", master=master, cnf={
            "as": "name", "source": alias, "height": height, "template": True,
        })

    # Tk 8.6 has no nsimage type. Rasterize the same system artwork there.
    from io import BytesIO
    from PIL import Image, ImageTk

    with Image.open(BytesIO(bytes(image.TIFFRepresentation()))) as source:
        width = max(1, round(height * source.width / source.height))
        bitmap = source.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(bitmap, master=master)
