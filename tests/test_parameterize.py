from optimizer.parameterize import events_to_vector, vector_to_events
SEED = [(0,"up",True),(630,"left",True),(680,"left",False),(710,"left",True)]
def test_round_trip_identity():
    vec, template = events_to_vector(SEED)
    assert vector_to_events(vec, template) == SEED
def test_vector_is_frames():
    vec, _ = events_to_vector(SEED)
    assert list(vec) == [0.0, 630.0, 680.0, 710.0]
