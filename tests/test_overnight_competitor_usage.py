from hookbrake.competitor_usage import antigravity_usage


def test_terminal_usage_is_not_a_sum_of_steps_or_cache():
    u=dict(input_tokens=220,output_tokens=5,thinking_tokens=3,cache_read_tokens=8000,total_tokens=225)
    got=antigravity_usage([{'event':'step_update','step_update':{'usage':u}},
                          {'event':'result','result':{'usage':u}}])
    assert got==dict(u,provider_requests=None)


def test_missing_terminal_usage_stays_unknown():
    assert antigravity_usage([{'event':'result','result':{'status':'ERROR'}}]) is None
    assert antigravity_usage([{'event':'step_update'}]) is None
