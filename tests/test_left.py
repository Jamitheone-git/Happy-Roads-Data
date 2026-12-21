import json

import pytest

from happyroads_data.left import left, main

PLANNED = [{'country': 'ao', 'extracts': ['a']}, {'country': 'cy', 'extracts': ['c']},
           {'country': 'se', 'extracts': ['s']}]


def _built(folder, *countries):
    """Each finished job's artifact, unpacked as the workflow unpacks it."""
    for country in countries:
        entry = folder / f'entry-{country}'
        entry.mkdir(parents=True)
        (entry / 'index.json').write_text(json.dumps({'countries': [{'id': country}]}),
                                          encoding='utf-8')
    return folder


def test_the_next_round_is_what_no_job_finished(tmp_path):
    assert left(PLANNED, _built(tmp_path, 'cy')) == [PLANNED[0], PLANNED[2]]


def test_a_round_in_which_nothing_finished_leaves_everything(tmp_path):
    # With no artifact at all the folder is never made.
    assert left(PLANNED, tmp_path / 'entries') == PLANNED


def test_nothing_left_is_an_empty_matrix_the_workflow_can_test_for(
        monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('MATRIX', json.dumps(PLANNED))
    main(['--entries', str(_built(tmp_path, 'ao', 'cy', 'se'))])

    assert capsys.readouterr().out == 'matrix=[]\n'


def test_a_country_missing_after_the_last_round_fails_the_run_by_name(monkeypatch, tmp_path):
    monkeypatch.setenv('MATRIX', json.dumps(PLANNED))

    with pytest.raises(SystemExit, match='ao, se'):
        main(['--entries', str(_built(tmp_path, 'cy')), '--check'])


def test_a_run_that_built_everything_passes_the_check(monkeypatch, tmp_path):
    monkeypatch.setenv('MATRIX', json.dumps(PLANNED))

    main(['--entries', str(_built(tmp_path, 'ao', 'cy', 'se')), '--check'])
