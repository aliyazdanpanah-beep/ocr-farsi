import pytest

from parsextract.core.exceptions import InvalidTransition
from parsextract.core.models import DocState as S
from parsextract.pipeline.state import ALLOWED, DocumentState


def walk(*states):
    st = DocumentState()
    for s in states:
        st.transition(s)
    return st


def test_happy_path_native():
    st = walk(S.PROCESSING, S.NATIVE_ATTEMPT, S.VALIDATING, S.COMPLETED)
    assert st.current == S.COMPLETED and st.is_terminal


def test_full_fallback_chain():
    st = walk(S.PROCESSING, S.NATIVE_ATTEMPT, S.VALIDATING, S.OCR_FALLBACK, S.VALIDATING,
              S.AI_FALLBACK, S.VALIDATING, S.FAILED)
    assert st.current == S.FAILED
    assert [s for s, _ in st.history][0] == S.DISCOVERED


def test_technical_error_skips_validation():
    walk(S.PROCESSING, S.NATIVE_ATTEMPT, S.OCR_FALLBACK, S.AI_FALLBACK, S.FAILED)


def test_two_ocr_providers_in_a_row():
    walk(S.PROCESSING, S.OCR_FALLBACK, S.OCR_FALLBACK, S.VALIDATING, S.COMPLETED)


def test_unsupported_from_discovered():
    assert walk(S.UNSUPPORTED).is_terminal


@pytest.mark.parametrize("bad", [
    (S.COMPLETED,),
    (S.PROCESSING, S.COMPLETED),
    (S.PROCESSING, S.NATIVE_ATTEMPT, S.PROCESSING),
    (S.PROCESSING, S.AI_FALLBACK, S.OCR_FALLBACK),
])
def test_illegal_transitions_raise(bad):
    with pytest.raises(InvalidTransition):
        walk(*bad)


@pytest.mark.parametrize("terminal", [S.COMPLETED, S.FAILED, S.UNSUPPORTED])
def test_terminal_states_are_final(terminal):
    assert ALLOWED[terminal] == set()


def test_history_records_reasons():
    st = DocumentState()
    st.transition(S.PROCESSING, "start")
    assert st.history[-1] == (S.PROCESSING, "start")
