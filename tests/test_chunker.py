"""Unit tests for transcript cleaning and speaker-turn chunking."""

from ingest.chunker import TranscriptChunk, clean, split_into_turns


def test_clean_removes_infosys_and_asian_paints_headers():
    raw_infosys = "External Document © 2025 Infosys Limited 8   \nSalil Parekh\nHello world.\n\n\n"
    assert clean(raw_infosys) == "Salil Parekh\nHello world."

    raw_ap = "19 | P a g e \n\nAmit Syngle: We see steady demand.\n"
    assert clean(raw_ap) == "Amit Syngle: We see steady demand."


def test_split_into_turns_standalone_speakers_and_qna_linking():
    pages = [
        (
            1,
            (
                "External Document © 2025 Infosys Limited 1\n"
                "CORPORATE PARTICIPANTS:\nSalil Parekh\nCEO\n"
                "ANALYSTS\nAnkur Rudra\nJP Morgan\n"
            ),
        ),
        (
            2,
            (
                "External Document © 2025 Infosys Limited 2\n"
                "Moderator\nWelcome to the call.\n"
                "Salil Parekh\nRevenue grew 3.8% year-on-year.\n"
            ),
        ),
        (
            3,
            (
                "External Document © 2025 Infosys Limited 3\n"
                "We continue to see strong AI demand.\n"
                "Moderator\nWe will now begin the question-and-answer session. "
                "The first question is from Ankur Rudra.\n"
                "Ankur Rudra\nWhy is guidance at 2% midpoint?\n"
                "Salil Parekh\nWe baked in macro uncertainty.\n"
                "Ankur Rudra\nThank you, and all the best.\n"
            ),
        ),
    ]

    chunks = split_into_turns(pages, company="infosys", quarter="FY26_Q1")

    assert len(chunks) == 3
    assert all(isinstance(c, TranscriptChunk) for c in chunks)
    assert all(c.speaker != "Moderator" for c in chunks)

    # Prepared remarks span pages 2-3
    assert chunks[0].speaker == "Salil Parekh"
    assert chunks[0].speaker_role == "management"
    assert chunks[0].section == "remarks"
    assert chunks[0].page_start == 2
    assert chunks[0].page_end == 3
    assert chunks[0].analyst is None

    # Q&A question and answer stay separate and linked to Ankur Rudra
    assert chunks[1].speaker == "Ankur Rudra"
    assert chunks[1].speaker_role == "analyst"
    assert chunks[1].section == "qna"
    assert chunks[1].analyst == "Ankur Rudra"

    assert chunks[2].speaker == "Salil Parekh"
    assert chunks[2].speaker_role == "management"
    assert chunks[2].section == "qna"
    assert chunks[2].analyst == "Ankur Rudra"


def test_split_into_turns_inline_colon_format():
    pages = [
        (
            1,
            (
                "1 | P a g e\nManagement:\nMr. Amit Syngle: MD & CEO\n"
                "Disclaimer: Memorandum of proceedings.\n"
            ),
        ),
        (
            2,
            (
                "2 | P a g e\n"
                "Amit Syngle: Decorative volume grew 3.9%.\n"
                "Moderator: We will now open the call for the Q&A session.\n"
                "Abneesh Roy (Nuvama): How is demand in urban markets?\n"
                "Amit Syngle: Urban demand is showing early green shoots.\n"
            ),
        ),
    ]

    chunks = split_into_turns(pages, company="asian_paints", quarter="FY26_Q1")

    assert len(chunks) == 3
    assert chunks[0].section == "remarks"
    assert chunks[0].speaker_role == "management"
    assert chunks[0].analyst is None
    assert chunks[1].speaker == "Abneesh Roy"
    assert chunks[1].speaker_role == "analyst"
    assert chunks[1].section == "qna"
    assert chunks[1].analyst == "Abneesh Roy"
    assert chunks[2].speaker == "Amit Syngle"
    assert chunks[2].speaker_role == "management"
    assert chunks[2].section == "qna"
    assert chunks[2].analyst == "Abneesh Roy"


def test_long_turn_splits_at_sentence_boundaries_with_overlap():
    sentences_p1 = " ".join(
        f"Sentence number {i} discusses revenue growth and margin trajectory." for i in range(1, 26)
    )
    sentences_p2 = " ".join(
        f"Sentence number {i} covers deal pipeline and cloud adoption." for i in range(26, 51)
    )
    pages = [
        (4, f"Salil Parekh\n{sentences_p1}"),
        (5, sentences_p2),
    ]

    chunks = split_into_turns(
        pages, company="infosys", quarter="FY26_Q1", max_words=200, overlap_sentences=2
    )

    assert len(chunks) >= 3
    assert all(c.speaker == "Salil Parekh" for c in chunks)
    assert all(len(c.text.split()) <= 200 for c in chunks)
    assert chunks[0].page_start == 4
    assert chunks[-1].page_end == 5
    # Verify sentence overlap between consecutive chunks
    first_tail = chunks[0].text.split(".")[-2].strip()
    assert first_tail in chunks[1].text
