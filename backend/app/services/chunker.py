from __future__ import annotations

from typing import Any, Dict, List

import tiktoken


def chunk_transcript(transcript: str, max_tokens: int = 700) -> List[Dict[str, Any]]:
    encoder = tiktoken.get_encoding("cl100k_base")
    tokens = encoder.encode(transcript)

    chunks = []
    step = max_tokens - 100
    for i in range(0, len(tokens), step):
        chunk_tokens = tokens[i : i + max_tokens]
        chunk_text = encoder.decode(chunk_tokens)
        chunks.append(
            {
                "text": chunk_text,
                "chunk_index": i // step if step else 0,
                "token_count": len(chunk_tokens),
            }
        )

    return chunks

