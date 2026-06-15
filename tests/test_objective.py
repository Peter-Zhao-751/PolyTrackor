from optimizer.objective import rollout_cost
def test_finished_cost_is_finish_frame():
    assert rollout_cost({"finished": True, "finish_frame": 49894, "frames_run": 49894, "checkpoints": 7}) == 49894
def test_unfinished_worse_than_finished():
    assert rollout_cost({"finished": False, "finish_frame": None, "frames_run": 60000, "checkpoints": 7}) > \
           rollout_cost({"finished": True, "finish_frame": 60000, "frames_run": 60000, "checkpoints": 7})
def test_more_checkpoints_is_better_when_unfinished():
    assert rollout_cost({"finished": False, "finish_frame": None, "frames_run": 1000, "checkpoints": 0b11}) < \
           rollout_cost({"finished": False, "finish_frame": None, "frames_run": 1000, "checkpoints": 0b1})
