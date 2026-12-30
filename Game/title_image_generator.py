from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


PROJECT_ROOT = Path(__file__).resolve().parent.parent
TITLE_ASSET_DIR = PROJECT_ROOT / "Discord Bot" / "Title Assets"
TITLE_PREVIEW_DIR = PROJECT_ROOT / "Title Image Previews"
GENERATOR_ASSET_DIR = TITLE_ASSET_DIR / "Generator Assets"

TEMPLATE_PATH = GENERATOR_ASSET_DIR / "epithet_blank.png"
FONT_PATH = GENERATOR_ASSET_DIR / "epithet_font.ttf"

FONT_SIZE = 400
STROKE_WIDTH = 32
TEXT_TOP = 155
MAX_TEXT_WIDTH = 3700

TEXT_FILL = (252, 232, 184, 255)
STROKE_FILL = (218, 144, 11, 255)


def _title_filename(display_name, image_filename=None):
    filename = str(
        image_filename or f"{display_name}.png"
    ).strip()
    filename = Path(filename).name

    if not filename.lower().endswith(".png"):
        filename = f"{Path(filename).stem}.png"

    return filename


def _render_text_layer(display_name):
    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError(
            f"Title template was not found: {TEMPLATE_PATH}"
        )

    font = (
        ImageFont.truetype(str(FONT_PATH), FONT_SIZE)
        if FONT_PATH.is_file() else ImageFont.load_default(size=FONT_SIZE)
    )

    probe = Image.new(
        "RGBA",
        (1, 1),
        (0, 0, 0, 0),
    )
    probe_draw = ImageDraw.Draw(probe)
    text_box = probe_draw.textbbox(
        (0, 0),
        display_name,
        font=font,
        stroke_width=STROKE_WIDTH,
    )

    padding = 4
    layer_width = text_box[2] - text_box[0] + padding * 2
    layer_height = text_box[3] - text_box[1] + padding * 2

    layer = Image.new(
        "RGBA",
        (layer_width, layer_height),
        (0, 0, 0, 0),
    )
    layer_draw = ImageDraw.Draw(layer)
    layer_draw.text(
        (
            padding - text_box[0],
            padding - text_box[1],
        ),
        display_name,
        font=font,
        fill=TEXT_FILL,
        stroke_width=STROKE_WIDTH,
        stroke_fill=STROKE_FILL,
    )

    visible_box = layer.getbbox()
    if visible_box is None:
        raise ValueError("The title did not produce visible text.")

    layer = layer.crop(visible_box)

    if layer.width > MAX_TEXT_WIDTH:
        layer = layer.resize(
            (
                MAX_TEXT_WIDTH,
                layer.height,
            ),
            Image.Resampling.LANCZOS,
        )

    return layer


def generate_title_image(
    display_name,
    image_filename=None,
    output_dir=None,
    overwrite=False,
):
    display_name = " ".join(str(display_name).split())
    if not display_name:
        raise ValueError("A title display name is required.")

    output_dir = Path(output_dir or TITLE_ASSET_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    filename = _title_filename(
        display_name,
        image_filename,
    )
    output_path = output_dir / filename

    if output_path.is_file() and not overwrite:
        return output_path

    background = Image.open(TEMPLATE_PATH).convert("RGBA")
    text_layer = _render_text_layer(display_name)

    if TEXT_TOP + text_layer.height > background.height:
        raise ValueError(
            f'Title "{display_name}" is too tall for the template.'
        )

    text_left = (
        background.width - text_layer.width
    ) // 2

    background.alpha_composite(
        text_layer,
        (
            text_left,
            TEXT_TOP,
        ),
    )
    background.save(
        output_path,
        format="PNG",
        optimize=True,
    )

    return output_path