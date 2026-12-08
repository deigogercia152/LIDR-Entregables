import query_examples


def test_the_five_queries_cover_the_five_angles() -> None:
    assert len(query_examples.QUERIES) == 5
    assert query_examples.K == 5


def test_format_response_prints_id_distance_type_and_a_120_char_preview() -> None:
    response = {
        "query": "OAuth",
        "k": 5,
        "search_time_ms": 12,
        "results": [
            {
                "chunk_id": 7,
                "document_id": 1,
                "chunk_type": "budget_component",
                "content": "[Project: X]\n[Sector]\n\n" + "y" * 300,
                "distance": 0.123456,
                "metadata": {"chunk_id": "BUD-1::AUTH-001"},
            }
        ],
    }

    text = query_examples.format_response("Componente directo conocido", response)

    assert "=== Componente directo conocido ===" in text
    assert "chunk_id=7  distance=0.1235  type=budget_component  [BUD-1::AUTH-001]" in text
    preview = text.splitlines()[-1].strip()
    assert preview.startswith("[Project: X] [Sector] yyy")  # saltos de línea aplanados
    assert len(preview) == 120


def test_an_empty_result_set_is_reported() -> None:
    response = {"query": "q", "k": 5, "search_time_ms": 1, "results": []}

    assert "sin resultados" in query_examples.format_response("x", response)
