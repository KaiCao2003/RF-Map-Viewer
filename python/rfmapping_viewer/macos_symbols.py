"""System-provided SF Symbols for Tk controls on macOS."""

from rfmapping_viewer.tk_support import tk


def system_symbol(master, name: str, size: int):
    from AppKit import NSImage

    # Tk 9's nsimage resolves -as name through +[NSImage imageNamed:].
    # Register the AppKit symbol under an app-scoped name before Tk copies it.
    alias = f"RFMapViewer.symbol.{name}"
    image = NSImage.imageNamed_(alias)
    if image is None:
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None).copy()
        image.setName_(alias)
    artwork = image.size()
    # Size both axes to the icon slot. A minus sign must stay as wide as a plus sign.
    scale = size / max(artwork.width, artwork.height)
    width = max(1, round(artwork.width * scale))
    height = max(1, round(artwork.height * scale))
    if "nsimage" in master.tk.call("image", "types"):
        return tk.Image("nsimage", master=master, cnf={
            "as": "name", "source": alias, "width": width, "height": height, "template": True,
        })

    # Tk 8.6 has no nsimage type. Rasterize the same system artwork there.
    from io import BytesIO
    from PIL import Image, ImageTk

    with Image.open(BytesIO(bytes(image.TIFFRepresentation()))) as source:
        bitmap = source.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(bitmap, master=master)
