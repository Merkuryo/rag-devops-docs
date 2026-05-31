#!/usr/bin/env python3
"""Gradio web UI for the DevOps Documentation RAG assistant."""

from __future__ import annotations

from pathlib import Path
from typing import Generator

import chromadb
import gradio as gr
import ollama

EMBED_MODEL = "nomic-embed-text"
LLM_MODEL = "llama3.2"
COLLECTION_NAME = "devops_docs"
CHROMA_DIR = "./chroma_db"

SYSTEM_PROMPT = (
    "You are a DevOps expert assistant. Answer questions using ONLY the provided "
    "documentation context. If the answer isn't in the context, say so explicitly. "
    "Always cite which document your answer comes from."
)


def get_collection() -> chromadb.Collection | None:
    """Connect to ChromaDB and return the collection, or None on failure."""
    if not Path(CHROMA_DIR).exists():
        return None
    client = chromadb.PersistentClient(path=CHROMA_DIR)
    try:
        return client.get_collection(COLLECTION_NAME)
    except Exception:
        return None


def format_sources(metadatas: list[dict], distances: list[float]) -> str:
    """Format source metadata into a readable markdown string."""
    if not metadatas:
        return "_No sources found._"
    lines = ["### Sources Consulted\n"]
    seen: set[str] = set()
    for meta, dist in zip(metadatas, distances):
        source = meta.get("source", "unknown")
        chunk = meta.get("chunk_index", 0)
        total = meta.get("total_chunks", "?")
        score = 1.0 - dist
        key = f"{source}:{chunk}"
        if key not in seen:
            seen.add(key)
            bar = "●●●" if score >= 0.85 else ("●●○" if score >= 0.70 else "●○○")
            lines.append(f"**{source}** (chunk {chunk}/{total}) — relevance: {score:.2f} {bar}\n")
    return "\n".join(lines)


def query_rag(
    message: str,
    history: list[tuple[str, str]],
    top_k: int,
    model: str,
) -> Generator[tuple[list[tuple[str, str]], str], None, None]:
    """Run RAG query and stream the response back to Gradio."""
    collection = get_collection()

    if collection is None:
        error_msg = (
            "⚠️ **ChromaDB not initialized.**\n\n"
            "Please run the ingestion script first:\n"
            "```bash\npython ingest.py\n```"
        )
        new_history = history + [(message, error_msg)]
        yield new_history, "_No sources — database not initialized._"
        return

    # Embed question
    try:
        embed_response = ollama.embed(model=EMBED_MODEL, input=message)
        embedding = embed_response["embeddings"][0]
    except Exception as exc:
        error_msg = f"⚠️ **Embedding error:** {exc}\n\nIs Ollama running?"
        new_history = history + [(message, error_msg)]
        yield new_history, "_Embedding failed._"
        return

    # Retrieve chunks
    results = collection.query(
        query_embeddings=[embedding],
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )
    documents: list[str] = results["documents"][0]
    metadatas: list[dict] = results["metadatas"][0]
    distances: list[float] = results["distances"][0]

    sources_md = format_sources(metadatas, distances)

    # Build context
    context_parts = [
        f"--- Source: {m.get('source', 'unknown')} ---\n{doc}\n"
        for doc, m in zip(documents, metadatas)
    ]
    context = "\n".join(context_parts)
    user_message = f"Context:\n{context}\n\nQuestion: {message}"

    # Stream answer
    partial_answer = ""
    new_history = history + [(message, "")]

    try:
        stream = ollama.chat(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
            stream=True,
        )
        for chunk in stream:
            token = chunk["message"]["content"]
            if token:
                partial_answer += token
                new_history[-1] = (message, partial_answer)
                yield new_history, sources_md
    except Exception as exc:
        error_msg = f"⚠️ **LLM error:** {exc}\n\nIs Ollama running with `{model}` available?"
        new_history[-1] = (message, error_msg)
        yield new_history, sources_md
        return

    yield new_history, sources_md


def create_ui() -> gr.Blocks:
    """Build and return the Gradio UI."""
    with gr.Blocks(
        title="DevOps Documentation Assistant",
        theme=gr.themes.Soft(),
        css=".sources-panel { font-size: 0.9em; }",
    ) as demo:
        gr.Markdown(
            "# 📚 DevOps Documentation Assistant\n"
            "Ask questions about your DevOps documentation. "
            "Powered by local LLM + RAG (ChromaDB + Ollama)."
        )

        with gr.Row():
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(
                    label="Chat",
                    height=500,
                    show_label=True,
                    bubble_full_width=False,
                )
                with gr.Row():
                    message_box = gr.Textbox(
                        placeholder="Ask a question about your DevOps docs...",
                        label="Your question",
                        scale=5,
                        lines=2,
                    )
                    submit_btn = gr.Button("Ask", variant="primary", scale=1)

                with gr.Row():
                    clear_btn = gr.Button("Clear Chat", variant="secondary")

            with gr.Column(scale=2, elem_classes=["sources-panel"]):
                sources_panel = gr.Markdown(
                    value="_Sources will appear here after you ask a question._",
                    label="Source Documents",
                )

        with gr.Accordion("Settings", open=False):
            with gr.Row():
                top_k_slider = gr.Slider(
                    minimum=1,
                    maximum=10,
                    value=5,
                    step=1,
                    label="Top-K chunks to retrieve",
                )
                model_input = gr.Textbox(
                    value=LLM_MODEL,
                    label="Ollama model",
                    placeholder="e.g. llama3.2, mistral",
                )

        gr.Markdown(
            "---\n"
            "💡 **Tips:** Run `python ingest.py` to index your docs. "
            "Add `.md` or `.txt` files to `./docs/` and re-run ingest."
        )

        submit_btn.click(
            fn=query_rag,
            inputs=[message_box, chatbot, top_k_slider, model_input],
            outputs=[chatbot, sources_panel],
        ).then(lambda: "", None, message_box)

        message_box.submit(
            fn=query_rag,
            inputs=[message_box, chatbot, top_k_slider, model_input],
            outputs=[chatbot, sources_panel],
        ).then(lambda: "", None, message_box)

        clear_btn.click(
            fn=lambda: ([], "_Sources will appear here after you ask a question._"),
            outputs=[chatbot, sources_panel],
        )

    return demo


if __name__ == "__main__":
    ui = create_ui()
    ui.launch(server_name="0.0.0.0", server_port=7860, share=False)
