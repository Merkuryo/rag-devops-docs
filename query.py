#!/usr/bin/env python3
"""Query the DevOps documentation RAG system."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterator

import chromadb
import ollama
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

console = Console()

EMBED_MODEL = "nomic-embed-text"
LLM_MODEL = "llama3.2"
COLLECTION_NAME = "devops_docs"
CHROMA_DIR = "./chroma_db"

SYSTEM_PROMPT = (
    "You are a DevOps expert assistant. Answer questions using ONLY the provided "
    "documentation context. If the answer isn't in the context, say so explicitly. "
    "Always cite which document your answer comes from."
)


def get_collection() -> chromadb.Collection:
    """Connect to ChromaDB and return the devops_docs collection."""
    if not Path(CHROMA_DIR).exists():
        console.print(
            "[red]Error: ChromaDB not initialized. Run [bold]python ingest.py[/bold] first.[/red]"
        )
        sys.exit(1)
    client = chromadb.PersistentClient(path=CHROMA_DIR)
    try:
        return client.get_collection(COLLECTION_NAME)
    except Exception:
        console.print(
            f"[red]Error: Collection '{COLLECTION_NAME}' not found. "
            "Run [bold]python ingest.py[/bold] first.[/red]"
        )
        sys.exit(1)


def embed_question(question: str) -> list[float]:
    """Embed the user question using Ollama."""
    response = ollama.embed(model=EMBED_MODEL, input=question)
    return response["embeddings"][0]


def retrieve_chunks(
    collection: chromadb.Collection, question: str, top_k: int
) -> tuple[list[str], list[dict], list[float]]:
    """Retrieve top-k relevant chunks from ChromaDB."""
    embedding = embed_question(question)
    results = collection.query(
        query_embeddings=[embedding],
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )
    documents: list[str] = results["documents"][0]
    metadatas: list[dict] = results["metadatas"][0]
    distances: list[float] = results["distances"][0]
    return documents, metadatas, distances


def build_context(documents: list[str], metadatas: list[dict]) -> str:
    """Build context string with source attribution for each chunk."""
    parts: list[str] = []
    for doc, meta in zip(documents, metadatas):
        source = meta.get("source", "unknown")
        parts.append(f"--- Source: {source} ---\n{doc}\n")
    return "\n".join(parts)


def stream_answer(question: str, context: str, model: str) -> Iterator[str]:
    """Stream an answer from Ollama using the provided context."""
    user_message = f"Context:\n{context}\n\nQuestion: {question}"
    stream = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        stream=True,
    )
    for chunk in stream:
        delta = chunk["message"]["content"]
        if delta:
            yield delta


def relevance_score(distance: float) -> str:
    """Convert cosine distance to a human-readable relevance label."""
    score = 1.0 - distance
    if score >= 0.85:
        return f"[green]{score:.2f}[/green] ●●●"
    if score >= 0.70:
        return f"[yellow]{score:.2f}[/yellow] ●●○"
    return f"[red]{score:.2f}[/red] ●○○"


def answer_question(
    question: str,
    collection: chromadb.Collection,
    top_k: int,
    model: str,
    output_json: bool,
) -> None:
    """Run the full RAG pipeline for one question."""
    if not output_json:
        console.print(Panel(f"[bold cyan]{question}[/bold cyan]", title="Question", border_style="cyan"))

    try:
        documents, metadatas, distances = retrieve_chunks(collection, question, top_k)
    except Exception as exc:
        console.print(f"[red]Retrieval error: {exc}[/red]")
        return

    if not documents:
        console.print("[yellow]No relevant documents found.[/yellow]")
        return

    context = build_context(documents, metadatas)

    if output_json:
        # Collect full response without streaming for JSON output
        full_response = ""
        try:
            for token in stream_answer(question, context, model):
                full_response += token
        except Exception as exc:
            full_response = f"Error: {exc}"
        sources = [
            {
                "source": m.get("source", "unknown"),
                "chunk_index": m.get("chunk_index", 0),
                "relevance": round(1.0 - d, 4),
            }
            for m, d in zip(metadatas, distances)
        ]
        output = {"question": question, "answer": full_response, "sources": sources}
        print(json.dumps(output, indent=2))
        return

    # Streaming display
    answer_text = Text()
    full_answer = ""

    with Live(
        Panel(answer_text, title="[bold green]Answer[/bold green]", border_style="green"),
        console=console,
        refresh_per_second=15,
    ) as live:
        try:
            for token in stream_answer(question, context, model):
                full_answer += token
                answer_text = Text(full_answer)
                live.update(
                    Panel(
                        answer_text,
                        title="[bold green]Answer[/bold green]",
                        border_style="green",
                    )
                )
        except Exception as exc:
            console.print(f"\n[red]LLM error: {exc}[/red]")
            return

    # Sources table
    sources_table = Table(title="Sources Consulted", border_style="dim")
    sources_table.add_column("Document", style="cyan")
    sources_table.add_column("Chunk", justify="right")
    sources_table.add_column("Relevance", justify="center")

    seen_sources: set[str] = set()
    for meta, dist in zip(metadatas, distances):
        source = meta.get("source", "unknown")
        chunk_idx = meta.get("chunk_index", 0)
        key = f"{source}:{chunk_idx}"
        if key not in seen_sources:
            seen_sources.add(key)
            sources_table.add_row(source, str(chunk_idx), relevance_score(dist))

    console.print(sources_table)


def interactive_loop(
    collection: chromadb.Collection, top_k: int, model: str, output_json: bool
) -> None:
    """Run interactive question-answering loop."""
    console.print(
        Panel.fit(
            "[bold]DevOps Documentation Assistant[/bold]\n"
            "Type your question, or [bold]quit[/bold]/[bold]exit[/bold] to stop.",
            border_style="blue",
        )
    )
    while True:
        try:
            question = console.input("\n[bold cyan]Question:[/bold cyan] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Exiting.[/dim]")
            break

        if not question:
            continue
        if question.lower() in {"quit", "exit", "q"}:
            console.print("[dim]Goodbye![/dim]")
            break

        answer_question(question, collection, top_k, model, output_json)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Query the DevOps documentation RAG assistant."
    )
    parser.add_argument("--question", "-q", help="Ask a single question and exit")
    parser.add_argument(
        "--top-k", type=int, default=5, help="Number of chunks to retrieve (default: 5)"
    )
    parser.add_argument(
        "--model", default=LLM_MODEL, help=f"Ollama model to use (default: {LLM_MODEL})"
    )
    parser.add_argument(
        "--interactive", "-i", action="store_true", help="Start interactive mode"
    )
    parser.add_argument(
        "--json", action="store_true", dest="output_json", help="Output answer as JSON"
    )
    args = parser.parse_args()

    collection = get_collection()

    if args.question:
        answer_question(args.question, collection, args.top_k, args.model, args.output_json)
    elif args.interactive or not args.question:
        interactive_loop(collection, args.top_k, args.model, args.output_json)


if __name__ == "__main__":
    main()
