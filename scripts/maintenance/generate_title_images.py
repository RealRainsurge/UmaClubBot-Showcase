import argparse

from Game.title_image_generator import (
    TITLE_ASSET_DIR,
    TITLE_PREVIEW_DIR,
    generate_title_image,
)


def existing_title_names():
    return sorted(
        path.stem
        for path in TITLE_ASSET_DIR.glob("*.png")
    )


def main():
    parser = argparse.ArgumentParser(
        description="Generate Tazuna-bot title images."
    )
    parser.add_argument(
        "titles",
        nargs="*",
        help="Title names to generate.",
    )
    parser.add_argument(
        "--existing",
        action="store_true",
        help="Generate every existing title again.",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help=(
            "Write into Title Assets instead of "
            "the safe preview folder."
        ),
    )
    args = parser.parse_args()

    titles = list(args.titles)

    if args.existing:
        titles.extend(existing_title_names())

    titles = list(dict.fromkeys(titles))

    if not titles:
        parser.error(
            "Provide at least one title or use --existing."
        )

    output_dir = (
        TITLE_ASSET_DIR
        if args.install
        else TITLE_PREVIEW_DIR
    )

    for title in titles:
        output_path = generate_title_image(
            title,
            f"{title}.png",
            output_dir=output_dir,
            overwrite=True,
        )
        print(f"Generated {output_path}")

    if not args.install:
        print()
        print(
            "These are previews only. "
            "Use --install after checking them."
        )


if __name__ == "__main__":
    main()