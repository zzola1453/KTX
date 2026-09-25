from ollama import Client

from app.config import get_settings


class Embedder:
    def __init__(self, client: Client | None = None, model: str | None = None):
        s = get_settings()
        self.client = client or Client(host=s.ollama_url, timeout=300)
        self.model = model or s.embed_model
        self.options = {"num_gpu": 0} if s.embed_on_cpu else None
        self.keep_alive = s.keep_alive

    def embed(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), batch_size):
            res = self.client.embed(
                model=self.model, input=texts[i : i + batch_size], options=self.options, keep_alive=self.keep_alive
            )
            out.extend(res.embeddings)
        return out

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]
