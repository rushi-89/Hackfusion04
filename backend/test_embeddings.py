import unittest
from unittest.mock import Mock, patch

from app.ai import embeddings


class EmbeddingRetryTests(unittest.TestCase):
    def test_retries_transient_503_then_succeeds(self):
        provider = Mock()
        provider.embed_query.side_effect = [
            type("ServiceUnavailable", (Exception,), {"status_code": 503})("temporary"),
            [0.1] * embeddings.EMBEDDING_DIMENSIONS,
        ]
        with patch.object(embeddings, "_client", return_value=provider), patch.object(
            embeddings.time, "sleep"
        ) as sleep:
            result = embeddings.embed_text("water supply issue")

        self.assertEqual(len(result), embeddings.EMBEDDING_DIMENSIONS)
        self.assertEqual(provider.embed_query.call_count, 2)
        sleep.assert_called_once()

    def test_retries_503_wrapped_by_langchain(self):
        wrapped = RuntimeError("Error embedding content")
        wrapped.__cause__ = type("ServerError", (Exception,), {"code": 503})("busy")
        provider = Mock()
        provider.embed_query.side_effect = [wrapped, [0.1] * embeddings.EMBEDDING_DIMENSIONS]
        with patch.object(embeddings, "_client", return_value=provider), patch.object(
            embeddings.time, "sleep"
        ):
            embeddings.embed_text("water supply issue")

        self.assertEqual(provider.embed_query.call_count, 2)

    def test_does_not_retry_non_transient_400(self):
        provider = Mock()
        provider.embed_query.side_effect = type(
            "BadRequest", (Exception,), {"status_code": 400}
        )("invalid request")
        with patch.object(embeddings, "_client", return_value=provider), patch.object(
            embeddings.time, "sleep"
        ) as sleep:
            with self.assertRaises(embeddings.EmbeddingServiceError):
                embeddings.embed_text("water supply issue")

        self.assertEqual(provider.embed_query.call_count, 1)
        sleep.assert_not_called()

    def test_batch_embedding_preserves_count_and_dimensions(self):
        provider = Mock()
        provider.embed_documents.return_value = [
            [0.1] * embeddings.EMBEDDING_DIMENSIONS,
            [0.2] * embeddings.EMBEDDING_DIMENSIONS,
        ]
        with patch.object(embeddings, "_client", return_value=provider):
            vectors = embeddings.embed_texts(["case one", "case two"])

        self.assertEqual(len(vectors), 2)
        self.assertTrue(all(len(vector) == embeddings.EMBEDDING_DIMENSIONS for vector in vectors))
        provider.embed_documents.assert_called_once()


if __name__ == "__main__":
    unittest.main()
