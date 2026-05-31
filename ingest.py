#!/usr/bin/env python3
"""Ingest DevOps documentation into ChromaDB for RAG retrieval."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Optional

import chromadb
import ollama
from langchain_text_splitters import RecursiveCharacterTextSplitter
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table

console = Console()

EMBED_MODEL = "nomic-embed-text"
COLLECTION_NAME = "devops_docs"
CHROMA_DIR = "./chroma_db"


def try_import_pypdf() -> Optional[object]:
    """Attempt to import pypdf; return the module or None."""
    try:
        import pypdf  # noqa: PLC0415
        return pypdf
    except ImportError:
        return None


def read_pdf(path: Path, pypdf) -> str:
    """Extract text from a PDF file using pypdf."""
    text_parts: list[str] = []
    with open(path, "rb") as f:
        reader = pypdf.PdfReader(f)
        for page in reader.pages:
            text = page.extract_text()
            if text:
                text_parts.append(text)
    return "\n".join(text_parts)


def read_file(path: Path, pypdf) -> Optional[str]:
    """Read a file and return its text content."""
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            console.print(f"[yellow]Warning: could not read {path}: {exc}[/yellow]")
            return None
    if suffix == ".pdf":
        if pypdf is None:
            console.print(
                f"[yellow]Warning: skipping {path.name} — install pypdf to process PDF files[/yellow]"
            )
            return None
        try:
            return read_pdf(path, pypdf)
        except Exception as exc:
            console.print(f"[yellow]Warning: could not parse PDF {path}: {exc}[/yellow]")
            return None
    return None


def collect_files(docs_dir: Path) -> list[Path]:
    """Recursively collect all supported files under docs_dir."""
    supported = {".md", ".txt", ".pdf"}
    return sorted(
        p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() in supported
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed a list of texts using Ollama nomic-embed-text."""
    embeddings: list[list[float]] = []
    for text in texts:
        response = ollama.embed(model=EMBED_MODEL, input=text)
        embeddings.append(response["embeddings"][0])
    return embeddings


def get_or_create_collection(
    client: chromadb.PersistentClient, reset: bool
) -> chromadb.Collection:
    """Get existing collection or create a new one, optionally resetting first."""
    if reset:
        try:
            client.delete_collection(COLLECTION_NAME)
            console.print(f"[yellow]Deleted existing collection '{COLLECTION_NAME}'[/yellow]")
        except Exception:
            pass
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    return collection


def ingest_file(
    path: Path,
    collection: chromadb.Collection,
    splitter: RecursiveCharacterTextSplitter,
    pypdf,
    verbose: bool,
) -> int:
    """Ingest a single file into the collection. Returns number of chunks added."""
    text = read_file(path, pypdf)
    if not text or not text.strip():
        if verbose:
            console.print(f"  [dim]Skipping empty file: {path.name}[/dim]")
        return 0

    chunks = splitter.split_text(text)
    if not chunks:
        return 0

    total_chunks = len(chunks)
    source_name = path.name

    embeddings = embed_texts(chunks)

    ids = [f"{source_name}::chunk_{i}" for i in range(total_chunks)]
    metadatas = [
        {
            "source": source_name,
            "source_path": str(path),
            "chunk_index": i,
            "total_chunks": total_chunks,
        }
        for i in range(total_chunks)
    ]

    # Upsert in batches of 100
    batch_size = 100
    for start in range(0, total_chunks, batch_size):
        end = start + batch_size
        collection.upsert(
            ids=ids[start:end],
            embeddings=embeddings[start:end],
            documents=chunks[start:end],
            metadatas=metadatas[start:end],
        )

    if verbose:
        console.print(f"  [green]✓[/green] {path.name}: {total_chunks} chunks")

    return total_chunks


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest DevOps documentation into ChromaDB for RAG."
    )
    parser.add_argument(
        "--docs-dir",
        default="./docs",
        help="Directory containing documentation files (default: ./docs)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete and recreate the ChromaDB collection before ingesting",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show detailed per-file output",
    )
    args = parser.parse_args()

    docs_dir = Path(args.docs_dir)
    if not docs_dir.exists():
        console.print(f"[red]Error: docs directory '{docs_dir}' does not exist[/red]")
        sys.exit(1)

    console.print(
        Panel.fit(
            "[bold blue]DevOps Docs Ingestion[/bold blue]\n"
            f"Docs dir: [cyan]{docs_dir.resolve()}[/cyan]\n"
            f"ChromaDB: [cyan]{Path(CHROMA_DIR).resolve()}[/cyan]\n"
            f"Embed model: [cyan]{EMBED_MODEL}[/cyan]",
            border_style="blue",
        )
    )

    pypdf = try_import_pypdf()
    if pypdf is None:
        console.print("[dim]pypdf not installed — PDF files will be skipped[/dim]")

    files = collect_files(docs_dir)
    if not files:
        console.print(f"[yellow]No supported files found in '{docs_dir}'[/yellow]")
        sys.exit(0)

    console.print(f"\nFound [bold]{len(files)}[/bold] file(s) to process\n")

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=50,
        separators=["\n\n", "\n", " ", ""],
    )

    client = chromadb.PersistentClient(path=CHROMA_DIR)
    collection = get_or_create_collection(client, args.reset)

    start_time = time.time()
    total_chunks = 0
    processed_files = 0
    failed_files = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("Ingesting files", total=len(files))

        for file_path in files:
            progress.update(task, description=f"Processing: [cyan]{file_path.name}[/cyan]")
            try:
                chunks_added = ingest_file(
                    file_path, collection, splitter, pypdf, args.verbose
                )
                total_chunks += chunks_added
                if chunks_added > 0:
                    processed_files += 1
                else:
                    failed_files += 1
            except Exception as exc:
                console.print(f"[red]Error processing {file_path.name}: {exc}[/red]")
                failed_files += 1
            finally:
                progress.advance(task)

    elapsed = time.time() - start_time

    table = Table(title="Ingestion Summary", border_style="green")
    table.add_column("Metric", style="bold")
    table.add_column("Value", style="cyan")
    table.add_row("Files processed", str(processed_files))
    table.add_row("Files skipped/failed", str(failed_files))
    table.add_row("Total chunks stored", str(total_chunks))
    table.add_row("Collection name", COLLECTION_NAME)
    table.add_row("Time elapsed", f"{elapsed:.2f}s")
    console.print("\n", table)

    if processed_files > 0:
        console.print(
            "\n[bold green]✓ Ingestion complete![/bold green] "
            "Run [cyan]python query.py[/cyan] to start querying."
        )
    else:
        console.print("\n[yellow]No files were successfully ingested.[/yellow]")


if __name__ == "__main__":
    main()
