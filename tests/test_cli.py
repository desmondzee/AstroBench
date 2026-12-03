from astrobench.cli import build_parser


def test_parser_has_data_runner_honesty_and_publish_groups():
    parser = build_parser()
    choices = parser._subparsers._group_actions[0].choices
    assert {"data", "runner", "honesty", "publish"} <= set(choices)
