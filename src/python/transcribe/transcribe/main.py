import logging
import sys
from pathlib import Path
from typing import Annotated

import typer
from tqdm import tqdm

from transcribe.formatter import Formatter
from transcribe.transcriber import Backend, Transcriber, create_transcriber

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

cli = typer.Typer(add_completion=False)


@cli.command()
def main(
    input_path: Annotated[Path, typer.Argument(exists=True, help="Path to input audio file")],
    backend: Annotated[
        Backend, typer.Option(help="Transcription backend ('whisper' or 'cohere'). Default: whisper.")
    ] = Backend.WHISPER,
    model: Annotated[
        str | None,
        typer.Option(
            help="Model name, preset, or local directory. Defaults to 'base' (whisper) or 'nano-int8' (cohere)."
        ),
    ] = None,
    language: Annotated[
        str | None,
        typer.Option(help="Language code (optional; defaults to auto-detect for whisper and 'en' for cohere)."),
    ] = None,
    template_file: Annotated[Path | None, typer.Option(exists=True, help="Jinja2 template file path.")] = None,
    template: Annotated[str | None, typer.Option(help="Jinja2 template string.")] = None,
    output_dest: Annotated[
        str, typer.Option(help="Output destination (file path or '-' for stdout). Default: stdout.")
    ] = "-",
) -> None:
    """Transcribe audio files locally using Whisper or Cohere backends and Jinja2 templates."""
    if template_file is not None and template is not None:
        typer.echo("Error: Cannot provide both --template-file and --template.", err=True)
        raise typer.Exit(code=2)

    default_model = "base" if backend == Backend.WHISPER else "nano-int8"
    effective_model = model or default_model

    try:
        logger.info(f"Loading '{backend.value}' backend with model '{effective_model}'...")
        transcriber: Transcriber = create_transcriber(backend=backend, model=model)

        logger.info(f"Transcribing '{input_path}'...")
        segments_gen, info = transcriber.transcribe(str(input_path), language=language)

        logger.info(f"Detected language '{info.language}' with probability {info.language_probability:.2f}")

        segments = []
        with tqdm(total=info.duration, unit="s", desc="Transcribing") as pbar:
            for segment in segments_gen:
                segments.append(segment)
                current = pbar.n
                if segment.end > current:
                    pbar.update(segment.end - current)

        logger.info("Formatting output...")
        template_file_str = str(template_file) if template_file else None
        result = Formatter.format_segments(segments, info, template_file_str, template)

        if output_dest == "-":
            typer.echo(result)
        else:
            with open(output_dest, "w") as f:
                f.write(result)
            logger.info(f"Output written to {output_dest}")

    except Exception as e:
        logger.error(f"Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    cli()
