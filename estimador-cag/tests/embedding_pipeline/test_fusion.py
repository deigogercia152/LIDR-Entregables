from app.embedding_pipeline.retrieval import reciprocal_rank_fusion


def test_an_id_ranked_well_in_both_lists_beats_a_single_first_place() -> None:
    # 2 is first lexically and second by vector; 1 is first by vector only.
    fused = reciprocal_rank_fusion([[1, 2, 3], [2, 4]], k=60)

    assert fused[0] == 2
    assert set(fused) == {1, 2, 3, 4}


def test_scores_follow_the_rrf_formula_with_ranks_starting_at_one() -> None:
    # k=1: id 1 -> 1/2 ; id 2 -> 1/3 + 1/2 ; id 3 -> 1/4
    assert reciprocal_rank_fusion([[1, 2, 3], [2]], k=1) == [2, 1, 3]


def test_ties_break_by_id_and_empty_rankings_add_nothing() -> None:
    assert reciprocal_rank_fusion([[9], [4], []], k=60) == [4, 9]
    assert reciprocal_rank_fusion([[], []], k=60) == []
