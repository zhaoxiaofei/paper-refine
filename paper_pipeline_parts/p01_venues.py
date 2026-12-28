# -*- coding: utf-8 -*-
# Part 01/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import urllib.error
import urllib.request
import zlib

try:
    from agent_common import model_runtime as _model_runtime
except ImportError:  # a test loader may not put the checkout root on sys.path
    import sys as _sys
    from pathlib import Path as _Path
    for _candidate in (_Path(__file__).resolve().parent,
                       _Path(__file__).resolve().parent.parent):
        if (_candidate / "agent-common" / "agent_common" / "model_runtime.py").is_file():
            _sys.path.insert(0, str(_candidate / "agent-common"))
            break
    from agent_common import model_runtime as _model_runtime

# =====================================================================
# VENUES AND JOURNALS
# =====================================================================
# A VENUE and a JOURNAL are two different things, and the pipeline keeps them
# apart:
#
#   * the VENUE is the requirement set a stage enforces: the submission rules
#     of a publishing venue (article-type word limits, figure-legend policy,
#     accepted submission formats, and so on). It is selected by ID and
#     realised by a venue PROFILE -- a JSON document, shipped under
#     `venue_profiles/` or written into the root by the operator. One profile
#     may cover a single journal ("nature-biotechnology"), a journal family
#     ("nature-portfolio") or no journal at all ("generic").
#   * the JOURNAL is the publication the manuscript is going to: free text
#     ("Nature Biotechnology", "Cell", "eLife"), used by the prompts to say
#     what the submission is for and to check it against the venue's rules.
#     On its own it selects nothing.
#
# A venue publishes several ARTICLE TYPES (Article, Brief Communication,
# Review, Resource, Analysis, Matters Arising, Letter to the Editor, ...), and
# the limits belong to the TYPE, not to the venue as a whole. The profile
# carries the venue's table (`article_types`), the root records which type the
# submission is (`setup --article-type`, `set-article-type`), and a type whose
# numbers the profile does not carry is COUNTED and reported against the
# venue's own content-types table -- never measured against another type's caps.
#
# All three live in `<root>/pipeline_config.json` (`venue`, `journal`,
# `article_type`) with a snapshot of the resolved profile (`venue_profile`), so
# a root keeps enforcing the rules it was set up with even if the shipped
# profiles change later. The precedence, highest first, is:
#
#   1. the flags of the command being run (`setup --venue/--journal`);
#   2. the root's pipeline_config.json (written by `setup`, `set-venue`,
#      `set-journal`);
#   3. the venue profile's `default_journal` (when no journal is recorded);
#   4. the built-in defaults: venue `nature-biotechnology` (this pipeline's
#      pre-venue behaviour) with no journal beyond that profile's default.
#
# A root whose venue is missing keeps working on the default venue (backward
# compatibility); a root whose venue ID resolves to nothing is reported by
# `status` and refused by the commands that must render prompts (see
# venue_profile_of / venue_config_findings). `--strict-venue` turns the
# MISSING or INCONSISTENT cases into hard errors, for a run that must not start
# on a guess (an unresolvable venue is refused either way, by every command that
# has to render a prompt).
VENUE_PROFILES_DIRNAME = "venue_profiles"
VENUE_PROFILE_SUFFIX = ".json"
VENUE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
JOURNAL_ALIAS_SPLIT_RE = re.compile(r"[^a-z0-9]+")


class VenueProfileError(ValueError):
    """A venue profile that cannot be used as written (or does not exist)."""

    def __init__(self, message: str, *, unknown: bool = False):
        super().__init__(message)
        self.unknown = unknown


#: How far a requested venue id/journal name may be from an existing profile's
#: name and still be recognised as the SAME venue: one insertion, deletion or
#: substitution after case/punctuation folding. `FrontiersInGenetics`,
#: `frontiers_in_genetics` and `Frontiers-in-Genetics` all fold to
#: `frontiersingenetics`; `Frontier_In_Genetics` (the `s` after `Frontier`
#: missing) folds to `frontieringenetics` and is one edit away, so all four name
#: the same venue.
VENUE_FUZZY_MAX_EDITS = 1
#: A folded key shorter than this must match EXACTLY. One edit on a two- or
#: three-letter slug pairs unrelated venues (`BMC`/`BMJ`) and would silently
#: skip a profile the operator actually asked to build.
VENUE_FUZZY_MIN_KEY = 4


def venue_name_key(text) -> str:
    """A venue/journal name folded to lowercase letters and digits.

    Case, whitespace, punctuation and accents are erased, so
    `Frontiers-in-Genetics` and `FrontiersInGenetics` share one key. A name with
    no ASCII letter or digit has an EMPTY key and never fuzzy-matches anything
    (an identity that folds to nothing is not an identity).
    """
    import unicodedata

    folded = unicodedata.normalize("NFKD", str(text or "").casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", folded)


def venue_id_from_text(text) -> str:
    """A venue-id slug derived from a free-text journal or venue name.

    `Frontiers in Genetics` -> `frontiers-in-genetics`. An empty/unusable name
    falls back to `venue` (the caller passes the id it wants the build to
    create; this only keeps it a valid slug).
    """
    import unicodedata

    folded = unicodedata.normalize("NFKD", str(text or "").casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if slug:
        return slug
    raw = str(text or "").strip()
    if not raw or not any(ch.isalnum() for ch in raw):
        return "venue"
    # A non-Latin name (e.g. 科学通报) folds to no ASCII slug; collapsing every
    # such journal to the single reserved id `venue` made distinct journals
    # collide and reuse/overwrite one profile (F35). A stable hash keeps a
    # valid, distinct ASCII id for each name.
    return "venue-" + hashlib.sha256(raw.casefold().encode("utf-8")).hexdigest()[:12]


def venue_keys_within_one_edit(a: str, b: str) -> bool:
    """True when folded keys `a` and `b` differ by at most one edit.

    One insertion/deletion/substitution is the documented tolerance; anything
    wider is a different venue name.
    """
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > VENUE_FUZZY_MAX_EDITS:
        return False
    if not la or not lb:
        return max(la, lb) <= VENUE_FUZZY_MAX_EDITS
    if la == lb:
        return sum(x != y for x, y in zip(a, b)) <= VENUE_FUZZY_MAX_EDITS
    if la > lb:
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1:]


def _journal_key(text) -> str:
    """A journal name reduced to letters/digits, for alias comparison."""
    import unicodedata

    # NFKD + combining-mark removal makes "Acta Médica" compare equal to
    # "Acta Medica"; the old `[^a-z0-9]+` split simply ERASED the accented
    # letter, so an exact non-ASCII journal name never matched its own profile
    # (F130). Keep Unicode letters after normalisation; only punctuation,
    # whitespace and underscores are separators.
    folded = unicodedata.normalize("NFKD", str(text or "").casefold())
    folded = "".join(ch for ch in folded
                     if not unicodedata.combining(ch))
    return re.sub(r"[\W_]+", "", folded, flags=re.UNICODE)


# The profiles shipped with this file, so a copy of paper_refine_pipeline.py without the
# `venue_profiles/` directory (a stripped single-file copy, a root created
# before the profiles were copied into it) still runs with the SAME rule set.
# `venue_profiles/nature-biotechnology.json` is the editable copy; this literal
# is generated as its field-for-field mirror (including counting, length_limits,
# captions, tables, sources and every article type), because a fallback that
# silently dropped those fields made M19 count every section and report the
# wrong main-text length (F06). Keep the two in sync (`test_venue_config.py`
# checks the normalized parity).
_DEFAULT_VENUE_PROFILE = {'id': 'nature-biotechnology',
 'label': 'Nature Biotechnology',
 'short': 'NBT',
 'description': "Nature Biotechnology (Nature Portfolio / Springer Nature), the pipeline's default "
                "venue. Every number in this profile is quoted from the journal's own public "
                'author pages, retrieved 2026-10-01: the Content Types page '
                '(https://www.nature.com/nbt/content) states Article abstract <= 150 words and '
                'main text <= 3,000 words excluding abstract, Methods, references and figure '
                'legends, Brief Communication abstract <= 70 words (3 sentences) with 1,000-1,500 '
                'words of main text including abstract, references and figure legends, Resource '
                'abstract 100-150 words with main text <= 3,000 words, Review 3,000-4,000 words, '
                'Perspective <= 3,000 words, Correspondence 300-800 words and Feature <= 3,000 '
                "words; the specialist Matters Arising page states 'ideally not exceed 1,200 "
                "words'. A type the page gives no number for (Analysis, Comment, News & Views, "
                'Book Review, Patent Article, Careers and Recruitment, Primer) carries null, so '
                "the stages count the section and name the venue's own table instead of borrowing "
                'the Article caps. The Article limits (150/3,000) keep the +10%/+25% margins the '
                'pipeline was originally written with (promoted caps 165/3,750); every other type '
                'is applied with no margin (relaxation 1.0).',
 'article_type': 'Article',
 'article_type_id': 'article',
 'default_article_type': 'article',
 'article_types': [{'id': 'article',
                    'label': 'Article',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Article': "
                              "'An Article is a substantial novel research study, with a complex "
                              "story often involving several techniques or approaches.' Format: "
                              "'Main text - up to 3,000 words, excluding abstract, Methods, "
                              'references and figure legends. Abstract - up to 150 words, '
                              'unreferenced. Display items - up to 6 items (figures and/or '
                              "tables).' The same entry prescribes the section order 'Introduction "
                              "(without heading), Results, Discussion, Online Methods' and "
                              'recommends up to 50 references, none of which this profile models.',
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                '2026-10-01), Article format: abstract <= 150 '
                                                'words, unreferenced; main text <= 3,000 words '
                                                'excluding abstract, Methods, references and '
                                                'figure legends',
                                      'abstract': {'base': 150,
                                                   'relaxation': 1.1,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Article' "
                                                           "format: 'Abstract - up to 150 words, "
                                                           "unreferenced.' The +10% relaxation is "
                                                           "this pipeline's own margin (the one "
                                                           'the shipped profile carried before '
                                                           'this verification), not an NBT rule; '
                                                           'the promoted cap is 165 words.'},
                                      'main_text': {'base': 3000,
                                                    'relaxation': 1.25,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            "(checked 2026-10-01), 'Article' "
                                                            "format: 'Main text - up to 3,000 "
                                                            'words, excluding abstract, Methods, '
                                                            "references and figure legends.' The "
                                                            "+25% relaxation is this pipeline's "
                                                            'own margin (unchanged from the rule '
                                                            'set the pipeline shipped with), not '
                                                            'an NBT rule; the promoted cap is '
                                                            '3,750 words. The same page caps '
                                                            'display items at 6 (figures and/or '
                                                            'tables) and recommends up to 50 '
                                                            'references -- neither is modelled '
                                                            'here.'},
                                      'cover_letter': {'min': 300,
                                                       'max': 500,
                                                       'total_max': None,
                                                       'source': 'master-prompt preference '
                                                                 '(300-500 words in the persuading '
                                                                 'part). Nature Biotechnology '
                                                                 'states no cover-letter word '
                                                                 'limit; its Preparing your '
                                                                 'material page '
                                                                 '(https://www.nature.com/nbt/submission-guidelines/preparing-your-submission, '
                                                                 'checked 2026-10-01) says only '
                                                                 "that 'The cover letter should "
                                                                 'explain the importance of the '
                                                                 'work, and why you consider it '
                                                                 'appropriate for the diverse '
                                                                 'readership of Nature '
                                                                 "Biotechnology', that it should "
                                                                 'disclose related manuscripts, '
                                                                 'prior editorial discussions and '
                                                                 '(for double-anonymized peer '
                                                                 'review) author affiliations, and '
                                                                 'that it is not seen by peer '
                                                                 'reviewers. No total-content cap '
                                                                 'is applied.'}},
                    'captions': {'published_limit': None,
                                 'default_cap': 0,
                                 'source': 'https://www.nature.com/nbt/submission-guidelines/aip-and-formatting '
                                           "(checked 2026-10-01), 'Figure legends': 'Ensure the "
                                           'legend does not exceed the word limit of the article '
                                           "type.' Nature Biotechnology publishes no separate "
                                           'legend word count, so published_limit is null and the '
                                           'pipeline counts legends without a cap.'}},
                   {'id': 'brief-communication',
                    'label': 'Brief Communication',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Brief "
                              "Communication': 'A Brief Communication reports a concise study of "
                              "high quality and broad interest.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                '2026-10-01), Brief Communication format: abstract '
                                                '3 sentences up to 70 words; main text 1,000-1,500 '
                                                'words including abstract, references and figure '
                                                'legends',
                                      'abstract': {'base': 70,
                                                   'relaxation': 1.0,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Brief "
                                                           "Communication' format: 'Brief "
                                                           'unreferenced abstract - 3 sentences, '
                                                           'up to 70 words, which will appear on '
                                                           "Medline.' The venue's own ceiling is "
                                                           'used with no margin (relaxation 1.0).'},
                                      'main_text': {'base': 1500,
                                                    'relaxation': 1.0,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            "(checked 2026-10-01), 'Brief "
                                                            "Communication' format: 'Main text - "
                                                            '1,000-1,500 words, including '
                                                            'abstract, references and figure '
                                                            "legends, and contains no headings.' "
                                                            "The profile uses the range's upper "
                                                            'bound (1,500) as base, applies no '
                                                            'margin (relaxation 1.0) and does not '
                                                            "model the venue's floor of 1,000 "
                                                            'words. The same entry caps the title '
                                                            'at 10 words (or 90 characters) and '
                                                            'display items at 2.'}},
                    'counting': {'main_text': {'excludes': ['acknowledgements',
                                                            'author-contributions',
                                                            'data-availability',
                                                            'competing-interests',
                                                            'funding',
                                                            'supplementary'],
                                               'source': 'https://www.nature.com/nbt/content '
                                                         "(checked 2026-10-01), 'Brief "
                                                         "Communication' format: 'Main text - "
                                                         '1,000-1,500 words, including abstract, '
                                                         'references and figure legends, and '
                                                         "contains no headings.'",
                                               'note': "NBT counts the Brief Communication's "
                                                       'abstract, references and figure legends '
                                                       'INSIDE the 1,000-1,500-word main text (the '
                                                       'type carries no headings); only back '
                                                       'matter (acknowledgements, funding, ...) '
                                                       'stays outside.'}},
                    'captions': None},
                   {'id': 'resource',
                    'label': 'Resource',
                    'source': 'https://www.nature.com/nbt/content (checked 2026-10-01), '
                              "'Resource': 'A Resource presents a large data set of broad utility, "
                              "interest and significance to the community.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                '2026-10-01), Resource format: abstract 100-150 '
                                                'words; main text <= 3,000 words excluding '
                                                'abstract, online Methods, references and figure '
                                                'legends',
                                      'abstract': {'base': 150,
                                                   'relaxation': 1.0,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Resource' "
                                                           "format: 'Abstract - 100-150 words, "
                                                           "unreferenced.' Base is the range's "
                                                           "upper bound (150); the venue's own "
                                                           'number is used with no margin '
                                                           '(relaxation 1.0).'},
                                      'main_text': {'base': 3000,
                                                    'relaxation': 1.0,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            "(checked 2026-10-01), 'Resource' "
                                                            "format: 'Main text - up to 3,000 "
                                                            'words (excluding abstract, online '
                                                            'Methods, references and figure '
                                                            "legends).' Applied with no margin "
                                                            '(relaxation 1.0); the same entry caps '
                                                            'display items at 6 and recommends up '
                                                            'to 50 references.'}},
                    'captions': None},
                   {'id': 'correspondence',
                    'label': 'Correspondence',
                    'source': 'https://www.nature.com/nbt/content (checked 2026-10-01), '
                              "'Correspondence': 'The Correspondence section provides a forum for "
                              "comment on issues relevant to the journal's community. This format "
                              "may not be used for presentation of research data or analysis.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                '2026-10-01), Correspondence format: 300-800 '
                                                'words; 1 display item; up to 10 references',
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Correspondence' "
                                                           'format, publishes no abstract for this '
                                                           'type (and no abstract word count); '
                                                           'base and relaxation are null so the '
                                                           'stages count any abstract without a '
                                                           'cap.'},
                                      'main_text': {'base': 800,
                                                    'relaxation': 1.0,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            '(checked 2026-10-01), '
                                                            "'Correspondence' format: "
                                                            "'Correspondence - between 300-800 "
                                                            "words'. Base is the range's upper "
                                                            'bound (800), applied with no margin '
                                                            "(relaxation 1.0); the venue's "
                                                            '300-word floor and its 1-display-item '
                                                            '/ 10-reference limits are not '
                                                            'modelled. Note the same page: '
                                                            "'Correspondence pieces are not "
                                                            'technical comments on peer-reviewed '
                                                            'research papers; these should be '
                                                            "submitted as Matters Arising.'"}},
                    'captions': None},
                   {'id': 'review',
                    'label': 'Review',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Review': "
                              "'A Review is an authoritative, balanced and scholarly survey of "
                              "recent developments in a research field.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                '2026-10-01), Review format: 3,000-4,000 words; up '
                                                'to 100 references',
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Review' format, "
                                                           'states no abstract and no abstract '
                                                           'word count for Reviews; base and '
                                                           'relaxation are null (no number '
                                                           'invented).'},
                                      'main_text': {'base': 4000,
                                                    'relaxation': 1.0,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            "(checked 2026-10-01), 'Review' "
                                                            "format: 'Main text - 3,000-4,000 "
                                                            "words'. Base is the range's upper "
                                                            'bound (4,000), applied with no margin '
                                                            "(relaxation 1.0); the venue's "
                                                            '3,000-word floor and its '
                                                            'recommendation of up to 100 '
                                                            'references are not modelled.'}},
                    'captions': None},
                   {'id': 'perspective',
                    'label': 'Perspective',
                    'source': 'https://www.nature.com/nbt/content (checked 2026-10-01), '
                              "'Perspective': 'A Perspective is a format for scholarly reviews and "
                              'discussions of the primary research literature that are too '
                              "technical for a Comment but do not meet the criteria for a Review.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                '2026-10-01), Perspective format: up to 3,000 '
                                                'words; up to 50 references',
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Perspective' "
                                                           'format, states no abstract and no '
                                                           'abstract word count for Perspectives; '
                                                           'base and relaxation are null (no '
                                                           'number invented).'},
                                      'main_text': {'base': 3000,
                                                    'relaxation': 1.0,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            "(checked 2026-10-01), 'Perspective' "
                                                            "format: 'Length - up to 3,000 words.' "
                                                            'Applied with no margin (relaxation '
                                                            '1.0); the same entry recommends up to '
                                                            '50 references.'}},
                    'captions': None},
                   {'id': 'analysis',
                    'label': 'Analysis',
                    'source': 'https://www.nature.com/nbt/articles?type=analysis (checked '
                              "2026-10-01) lists the journal's Analyses; the submitting Content "
                              'Types page (https://www.nature.com/nbt/content) does not list '
                              'Analysis and states no numbers for it',
                    'length_limits': {'source': 'Nature Biotechnology publishes Analyses on its '
                                                'own site '
                                                '(https://www.nature.com/nbt/articles?type=analysis, '
                                                'checked 2026-10-01) but its Content Types page '
                                                '(https://www.nature.com/nbt/content, checked '
                                                '2026-10-01) does not list Analysis as a '
                                                'submittable type and publishes no abstract or '
                                                'main-text word count for it',
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'No number published: '
                                                           'https://www.nature.com/nbt/content '
                                                           '(checked 2026-10-01) carries no '
                                                           "'Analysis' entry and no abstract word "
                                                           'count for it, so base and relaxation '
                                                           'are null rather than guessed; the '
                                                           'stages count the abstract and report '
                                                           "against the venue's own page."},
                                      'main_text': {'base': None,
                                                    'relaxation': None,
                                                    'note': 'No number published: '
                                                            'https://www.nature.com/nbt/content '
                                                            '(checked 2026-10-01) carries no '
                                                            "'Analysis' entry and no main-text "
                                                            'word count for it, so base and '
                                                            'relaxation are null rather than '
                                                            'guessed. The type is kept in this '
                                                            'profile because the journal does '
                                                            'publish Analyses '
                                                            '(https://www.nature.com/nbt/articles?type=analysis) '
                                                            "and a root configured with 'analysis' "
                                                            'must keep resolving.'}},
                    'captions': None},
                   {'id': 'comment',
                    'label': 'Comment',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Comment': "
                              "'A Comment is a flexible format that focuses on the scientific, "
                              'commercial, ethical, legal, societal, or political issues '
                              "surrounding research.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                "2026-10-01), Comment format: 'Length - typically "
                                                '1-4 pages, although some may be longer. There are '
                                                "no specific structural guidelines.'",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Comment' "
                                                           'format, states no abstract and no '
                                                           'abstract word count; base and '
                                                           'relaxation are null (no number '
                                                           'invented).'},
                                      'main_text': {'base': None,
                                                    'relaxation': None,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            "(checked 2026-10-01), 'Comment' "
                                                            "format gives a PAGE range ('typically "
                                                            '1-4 pages, although some may be '
                                                            "longer'), not a word count, so base "
                                                            'and relaxation are null; a page limit '
                                                            'is not a word count and this schema '
                                                            'does not model it. The same entry '
                                                            'says references should be used '
                                                            'sparingly, up to 15, and that '
                                                            "Comments 'do not normally contain "
                                                            "primary research data'."}},
                    'captions': None},
                   {'id': 'matters-arising',
                    'label': 'Matters Arising',
                    'source': 'https://www.nature.com/nbt/submission-guidelines/matters-arising '
                              "(checked 2026-10-01): 'Matters Arising are exceptionally "
                              'interesting and timely scientific comments and clarifications on '
                              "original research papers published in Nature Biotechnology.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/submission-guidelines/matters-arising '
                                                "(checked 2026-10-01): 'The main text should be as "
                                                'concise as possible, and ideally not exceed 1,200 '
                                                'words. Any extended Methods may be reported as '
                                                "Supplementary Information.'",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'https://www.nature.com/nbt/submission-guidelines/matters-arising '
                                                           '(checked 2026-10-01) publishes no '
                                                           'abstract word count: it says only that '
                                                           "'Contributions should start with a "
                                                           'brief paragraph that summarizes the '
                                                           'message of the article without '
                                                           'specialized terminology, for a '
                                                           'non-specialist readership. This '
                                                           'paragraph should be used as the '
                                                           "abstract for submission purposes.' "
                                                           'base and relaxation are null (no '
                                                           'number invented).'},
                                      'main_text': {'base': 1200,
                                                    'relaxation': 1.0,
                                                    'note': 'https://www.nature.com/nbt/submission-guidelines/matters-arising '
                                                            "(checked 2026-10-01): 'The main text "
                                                            'should be as concise as possible, and '
                                                            "ideally not exceed 1,200 words.' The "
                                                            'venue states this as an ideal '
                                                            'ceiling, so the profile applies the '
                                                            'number with no margin (relaxation '
                                                            "1.0); the same page's guideline of up "
                                                            'to 15 references is not modelled.'}},
                    'captions': None},
                   {'id': 'feature',
                    'label': 'Feature',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Feature': "
                              "'A Feature encompasses both the technical and commercial aspects of "
                              "any topic relevant to our readership.' The page marks Features "
                              '(with Comment, News & Views, Book Review, Patent Article, Careers '
                              'and Recruitment, Primer and Correspondence) as non-primary content '
                              'that is not eligible for Open Access.',
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                "2026-10-01), Feature format: 'Length - up to "
                                                '3,000 words. Use of tables and figures is '
                                                'strongly encouraged. Written in a journalistic '
                                                'style, accessible to a wide range of '
                                                "non-specialist readers.'",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'https://www.nature.com/nbt/content '
                                                           "(checked 2026-10-01), 'Feature' "
                                                           'format, states no abstract and no '
                                                           'abstract word count; base and '
                                                           'relaxation are null (no number '
                                                           'invented).'},
                                      'main_text': {'base': 3000,
                                                    'relaxation': 1.0,
                                                    'note': 'https://www.nature.com/nbt/content '
                                                            "(checked 2026-10-01), 'Feature' "
                                                            "format: 'Length - up to 3,000 words.' "
                                                            'Applied with no margin (relaxation '
                                                            '1.0). Note this is a non-primary, '
                                                            'journalistic content type (see the '
                                                            "same page's footnote), not a research "
                                                            'manuscript; the review and rewrite '
                                                            'models assume a research package and '
                                                            'will report most checks as not '
                                                            'applicable.'}},
                    'captions': None},
                   {'id': 'news-and-views',
                    'label': 'News & Views',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'News & "
                              "Views': articles that 'inform readers about the latest advances in "
                              "biotechnology'; 'Unsolicited contributions will not normally be "
                              "considered' and they 'are not peer reviewed'.",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                "2026-10-01), 'News & Views' entry",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'No number published: '
                                                           'https://www.nature.com/nbt/content '
                                                           '(checked 2026-10-01) gives News & '
                                                           'Views no abstract and no word count; '
                                                           'base and relaxation are null (no '
                                                           'number invented).'},
                                      'main_text': {'base': None,
                                                    'relaxation': None,
                                                    'note': 'No number published: '
                                                            'https://www.nature.com/nbt/content '
                                                            '(checked 2026-10-01) gives News & '
                                                            'Views no main-text word count; base '
                                                            'and relaxation are null (no number '
                                                            'invented). The same page states these '
                                                            'pieces are commissioned and not peer '
                                                            'reviewed.'}},
                    'captions': None},
                   {'id': 'book-review',
                    'label': 'Book Review',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Book "
                              "Review': 'Book Reviews are by prior arrangement only, although "
                              "suggestions are welcome. Book reviews are not peer reviewed.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                "2026-10-01), 'Book Review' entry",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'No number published: '
                                                           'https://www.nature.com/nbt/content '
                                                           '(checked 2026-10-01) gives Book '
                                                           'Reviews no abstract and no word count; '
                                                           'base and relaxation are null (no '
                                                           'number invented).'},
                                      'main_text': {'base': None,
                                                    'relaxation': None,
                                                    'note': 'No number published: '
                                                            'https://www.nature.com/nbt/content '
                                                            '(checked 2026-10-01) gives Book '
                                                            'Reviews no main-text word count; base '
                                                            'and relaxation are null (no number '
                                                            'invented).'}},
                    'captions': None},
                   {'id': 'patent-article',
                    'label': 'Patent Article',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Patent "
                              "Article': 'A Patent Article offers our readership an expert insight "
                              'and analysis of the legal issues that pertain to our field of '
                              "science, including patenting, licensing, and technology transfer.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                "2026-10-01), 'Patent Article' entry",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'No number published: '
                                                           'https://www.nature.com/nbt/content '
                                                           '(checked 2026-10-01) gives Patent '
                                                           'Articles no abstract and no word '
                                                           'count; base and relaxation are null '
                                                           '(no number invented).'},
                                      'main_text': {'base': None,
                                                    'relaxation': None,
                                                    'note': 'No number published: '
                                                            'https://www.nature.com/nbt/content '
                                                            '(checked 2026-10-01) gives Patent '
                                                            'Articles no main-text word count; '
                                                            'base and relaxation are null (no '
                                                            'number invented).'}},
                    'captions': None},
                   {'id': 'careers-and-recruitment',
                    'label': 'Careers and Recruitment',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Careers "
                              "and Recruitment': 'A Careers and Recruitment article provides a "
                              'view on training, career development or hiring issues and '
                              "information on the job market.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                "2026-10-01), 'Careers and Recruitment' entry",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'No number published: '
                                                           'https://www.nature.com/nbt/content '
                                                           '(checked 2026-10-01) gives this type '
                                                           'no abstract and no word count; base '
                                                           'and relaxation are null (no number '
                                                           'invented).'},
                                      'main_text': {'base': None,
                                                    'relaxation': None,
                                                    'note': 'No number published: '
                                                            'https://www.nature.com/nbt/content '
                                                            '(checked 2026-10-01) gives this type '
                                                            'no main-text word count; base and '
                                                            'relaxation are null (no number '
                                                            'invented).'}},
                    'captions': None},
                   {'id': 'primer',
                    'label': 'Primer',
                    'source': "https://www.nature.com/nbt/content (checked 2026-10-01), 'Primer': "
                              "'A Primer describes an approach to computational analysis in simple "
                              "terms.'",
                    'length_limits': {'source': 'https://www.nature.com/nbt/content (checked '
                                                "2026-10-01), 'Primer' entry",
                                      'abstract': {'base': None,
                                                   'relaxation': None,
                                                   'note': 'No number published: '
                                                           'https://www.nature.com/nbt/content '
                                                           '(checked 2026-10-01) gives Primers no '
                                                           'abstract and no word count; base and '
                                                           'relaxation are null (no number '
                                                           'invented).'},
                                      'main_text': {'base': None,
                                                    'relaxation': None,
                                                    'note': 'No number published: '
                                                            'https://www.nature.com/nbt/content '
                                                            '(checked 2026-10-01) gives Primers no '
                                                            'main-text word count; base and '
                                                            'relaxation are null (no number '
                                                            'invented).'}},
                    'captions': None}],
 'journals': ['Nature Biotechnology'],
 'journal_aliases': ['NBT', 'Nat. Biotechnol.', 'Nature Biotech', 'Nature Biotechnology (NBT)'],
 'journal_patterns': [],
 'accepts_any_journal': False,
 'default_journal': 'Nature Biotechnology',
 'foreign_container_headings': ['Lead contact',
                                'Resource availability',
                                'Materials availability',
                                'Method details',
                                'Key resources',
                                'Key resources table'],
 'leftover_phrases': ['lead contact',
                      'this study did not generate new unique reagents',
                      'requests for resources'],
 'numbering': 'citation',
 'references': {'flag_preprints': True},
 'length_limits': {'source': 'https://www.nature.com/nbt/content (checked 2026-10-01), Article '
                             'format: abstract <= 150 words, unreferenced; main text <= 3,000 '
                             'words excluding abstract, Methods, references and figure legends',
                   'abstract': {'base': 150,
                                'relaxation': 1.1,
                                'note': 'https://www.nature.com/nbt/content (checked 2026-10-01), '
                                        "'Article' format: 'Abstract - up to 150 words, "
                                        "unreferenced.' The +10% relaxation is this pipeline's own "
                                        'margin (unchanged from the shipped profile), not an NBT '
                                        'rule; the promoted cap is 165 words.'},
                   'main_text': {'base': 3000,
                                 'relaxation': 1.25,
                                 'note': 'https://www.nature.com/nbt/content (checked 2026-10-01), '
                                         "'Article' format: 'Main text - up to 3,000 words, "
                                         'excluding abstract, Methods, references and figure '
                                         "legends.' The +25% relaxation is this pipeline's own "
                                         'margin (unchanged from the shipped profile), not an NBT '
                                         'rule; the promoted cap is 3,750 words.'},
                   'cover_letter': {'min': 300,
                                    'max': 500,
                                    'total_max': None,
                                    'source': 'master-prompt preference (300-500 words in the '
                                              'persuading part). Nature Biotechnology states no '
                                              'cover-letter word limit; its Preparing your '
                                              'material page '
                                              '(https://www.nature.com/nbt/submission-guidelines/preparing-your-submission, '
                                              "checked 2026-10-01) says the letter 'should explain "
                                              'the importance of the work, and why you consider it '
                                              'appropriate for the diverse readership of Nature '
                                              "Biotechnology' and lists the disclosures it must "
                                              'carry. No total-content cap is applied.'}},
 'counting': {'main_text': {'excludes': ['abstract',
                                         'methods',
                                         'references',
                                         'figure-legends',
                                         'acknowledgements',
                                         'author-contributions',
                                         'data-availability',
                                         'competing-interests',
                                         'funding',
                                         'supplementary'],
                            'source': 'https://www.nature.com/nbt/content (checked 2026-10-01), '
                                      "'Article' format: 'Main text - up to 3,000 words, excluding "
                                      "abstract, Methods, references and figure legends.'",
                            'note': "The Article's main-text count excludes the abstract, Methods, "
                                    'references and figure legends (back matter such as '
                                    'acknowledgements and funding is outside too). This is Nature '
                                    "Biotechnology's own convention, not a pipeline fallback: a "
                                    'profile that states no convention counts every section.'}},
 'captions': {'published_limit': None,
              'default_cap': 0,
              'source': 'https://www.nature.com/nbt/submission-guidelines/aip-and-formatting '
                        "(checked 2026-10-01), 'Figure legends': 'Ensure the legend does not "
                        "exceed the word limit of the article type.' Nature Biotechnology "
                        'publishes no legend word count of its own, so published_limit is null and '
                        'the stages count legends without a cap (default_cap 0).'},
 'tables': {'source': "Nature Biotechnology formatting guide, '2 - Tables' "
                      '(https://www.nature.com/nbt/for-authors/formatting-guide, checked '
                      "2026-10-04): 'Please include tables at the end of your text document. "
                      "Complex tables can be submitted as a separate Excel file.' The guide does "
                      'not state which side of a table carries its title/legend, so the caption '
                      "side follows established academic convention (level 3 of this pipeline's "
                      "fallback chain): a table's own title/legend sits immediately before the "
                      'table.',
            'note': 'This venue declares NO special table: every table of the main text follows '
                    "the rule (the guide's own exception -- a complex table shipped as a separate "
                    'Excel file -- is a separate FILE, not a differently shaped table in the '
                    'manuscript).',
            'placement': 'end',
            'caption': 'before',
            'special': []},
 'submission': {'pdf_accepted': True,
                'formats': ['PDF', 'Word', 'TeX/LaTeX'],
                'pdf_note': "Nature Biotechnology accepts a PDF for the INITIAL submission -- 'We "
                            'accept initial submissions in PDF, Word or TeX/LaTeX formats; if you '
                            "are using TeX/LaTeX, please submit compiled PDFs' "
                            '(https://www.nature.com/nbt/submission-guidelines/initial-formatting, '
                            'checked 2026-10-01) -- so a reader or editor may open exactly that '
                            "PDF. The accepted version must be Word or TeX/LaTeX: 'Please submit "
                            'your manuscript in either Word or TeX/LaTeX format. We do not accept '
                            "PDFs for final submissions' "
                            '(https://www.nature.com/nbt/submission-guidelines/aip-and-formatting, '
                            'checked 2026-10-01).',
                'initial_submission_note': 'https://www.nature.com/nbt/submission-guidelines/initial-formatting '
                                           "(checked 2026-10-01): 'Your initial submission does "
                                           'not need to be specially formatted, as long as the '
                                           'study is described in a way that is suitable for '
                                           "editorial assessment and peer review.'",
                'latex_note': 'https://www.nature.com/nbt/submission-guidelines/aip-and-formatting '
                              "(checked 2026-10-01): 'To submit a TeX/LaTeX file, please use any "
                              'of the standard class files such as article.cls, revtex.cls or '
                              "amsart.cls', and 'For further guidelines on TeX/LaTeX, please visit "
                              'https://www.springernature.com/gp/authors/campaigns/latex-author-support '
                              "where you can download the Springer Nature LaTeX template.' A copy "
                              'of that template is staged in nature-biotechnology.official/.'},
 'prompt': {'subject': 'a Nature Biotechnology (NBT) manuscript submission',
            'editor': 'a Nature Biotechnology editor or reviewer',
            'requirements': 'the Nature Biotechnology author guidelines and submission '
                            'requirements',
            'requirement_authority': 'Nature Biotechnology',
            'guidelines_source': 'the current Nature Biotechnology author guidelines (submission '
                                 'guidelines, content types and formatting requirements at '
                                 'nature.com/nbt/submission-guidelines and '
                                 'nature.com/nbt/content)'},
 'sources': {'submission_guidelines': 'https://www.nature.com/nbt/submission-guidelines',
             'content_types': 'https://www.nature.com/nbt/content',
             'initial_formatting': 'https://www.nature.com/nbt/submission-guidelines/initial-formatting',
             'preparing_your_submission': 'https://www.nature.com/nbt/submission-guidelines/preparing-your-submission',
             'formatting_requirements': 'https://www.nature.com/nbt/submission-guidelines/aip-and-formatting',
             'matters_arising': 'https://www.nature.com/nbt/submission-guidelines/matters-arising',
             'analysis_article_type_browse': 'https://www.nature.com/nbt/articles?type=analysis',
             'official_latex_template': 'https://www.springernature.com/gp/authors/campaigns/latex-author-support',
             'official_chemdraw_stylesheet': 'https://www.nature.com/documents/nr-chemdraw-stylesheet.cds',
             'checked': '2026-10-01',
             'note': 'Every word count in this file is quoted from the Nature Biotechnology (or '
                     'Springer Nature) pages above, retrieved 2026-10-01. Where a content type has '
                     "no published number the profile carries null and says so in that entry's "
                     "note, rather than borrowing another type's caps or inventing a limit. The "
                     'Article type keeps the +10%/+25% margins the pipeline was originally written '
                     'with; every other type is applied with no margin (relaxation 1.0).'},
 'figure_text': {'min_pt': 5,
                 'source': 'Nature portfolio figure guidelines: the smallest text in a figure '
                           'should be at least 5 pt at the printed size (checked 2026-10-01).'},
 'image_dpi': {'min_dpi': 450,
               'source': 'Nature portfolio figure guidelines: images should be at least 450 dpi at '
                         'final size (checked 2026-10-01).'}}

_GENERIC_VENUE_PROFILE = {
    "id": "generic",
    "label": "generic venue (no venue-specific rules)",
    # "short" is the noun the prompts drop into phrases like "not a <short>
    # rule"; for a venue with no brand, the honest noun is the venue itself.
    "short": "VENUE",
    "description": "A venue-agnostic profile: it sets no word limits, no legend cap and no "
                   "submission-format rule of its own. Every stage still enumerates the "
                   "counts, and the artifact must name the limit the target journal's own "
                   "guidelines state, with its source. Use it when the venue publishes no "
                   "rule the pipeline can carry, or as the starting point for a custom "
                   "profile (`set-venue <id> --profile FILE`).",
    "default_article_type": "article",
    # It STATES its own counting convention (rule 3: a profile that states none is
    # never filled with another venue's section list). Same block as
    # `venue_profiles/generic.json`.
    "counting": {"main_text": {"excludes": []},
                 "source": "the generic profile states no venue convention: every "
                           "section is counted"},
    "article_types": [
        {"id": "article", "label": "Article",
         "source": "the target journal's own author guidelines",
         "length_limits": {
             "source": "the target journal's own author guidelines (this venue profile publishes "
                       "no number; the stage names the limit and its source in its artifact)",
             "abstract": {"base": None, "relaxation": None},
             "main_text": {"base": None, "relaxation": None},
             "cover_letter": {
                 "min": 300, "max": 500,
                 "source": "master-prompt preference (300-500 words in the persuading part); the "
                           "venue profile states no venue cover-letter limit",
             },
         },
         "captions": {
             "published_limit": None,
             "default_cap": 0,
             "source": "this venue profile states no figure-legend length rule; every legend's "
                       "word count is recorded and compared with the target journal's own "
                       "guidelines by the author",
         }},
    ],
    "journals": [],
    "journal_aliases": [],
    "accepts_any_journal": True,
    "default_journal": "",
    "submission": {
        "pdf_accepted": None,
        "formats": [],
        "pdf_note": "this venue profile does not state which formats the venue accepts, and a "
                    "reader or editor may still open the PDF shipped beside the editable "
                    "source",
    },
    "prompt": {
        "subject": "a manuscript submission for the target journal",
        "editor": "an editor or reviewer at the target journal",
        "requirements": "the target journal's author guidelines and submission requirements",
        "requirement_authority": "the target journal",
        "guidelines_source": "the target journal's author guidelines (prefer a local copy "
                             "in the corpus)",
    },
}

def _read_shipped_venue_json(p: Path):
    """Read the shipped default profile bounded and no-follow.

    This runs while p01 executes at import time to build `BUILTIN_VENUE_PROFILES`,
    before p04 defines `read_json`; use it when available, otherwise apply the
    same descriptor checks here so a FIFO/symlink/oversized file cannot block
    or exhaust the import.
    """
    reader = globals().get("read_json")
    if callable(reader):
        return reader(p, revive=False)
    fd = None
    try:
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            return None
        cap = int(globals().get("MAX_JSON_BYTES") or (64 * 1024 * 1024))
        if st.st_size > cap:
            return None
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or fst.st_size > cap:
            return None
        chunks, remaining = [], cap + 1
        while remaining > 0:
            chunk = os.read(fd, min(remaining, 1 << 20))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
    except OSError:
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if len(raw) > cap:
        return None
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        return None


def _shipped_default_venue_profile() -> dict:
    """The default profile's SINGLE SOURCE OF TRUTH.

    `add-venue` can update the shipped `venue_profiles/<default>.json` with
    numbers verified against the journal's own pages and new article types.
    A normal checkout always reads the shipped file (the single source of
    truth); the embedded literal below is the fallback for a STRIPPED
    deployment (script only, no venue_profiles/). It mirrors the shipped file
    field-for-field so a missing/unreadable JSON cannot silently downgrade the
    rule set (no counting convention, fewer article types, missing limits/F06).
    """
    error = None
    try:
        p = (Path(__file__).resolve().parent / VENUE_PROFILES_DIRNAME
             / f"{DEFAULT_VENUE}{VENUE_PROFILE_SUFFIX}")
        data = _read_shipped_venue_json(p)
        if data is None:
            error = (f"{p}: not readable JSON (missing, a symlink/FIFO/device, over the "
                     f"size budget, or malformed)")
        if isinstance(data, dict) \
                and str(data.get("id") or "").strip().lower() == DEFAULT_VENUE:
            return data
        if error is None:
            error = f"{p}: JSON does not declare id {DEFAULT_VENUE!r}"
        # A stripped deployment (script only, no venue_profiles/) legitimately
        # uses the embedded legacy rule set. When the store IS present, a
        # missing or malformed shipped default silently downgraded the root to
        # the 8-type legacy profile (F07): name the fallback so the operator can
        # repair the file instead of discovering a different rule set later.
        store = p.parent
        try:
            populated = store.is_dir() and any(store.iterdir())
            fallback_len = len(_DEFAULT_VENUE_PROFILE.get("article_types") or ())
        except OSError:
            populated = False
            fallback_len = 0
        if populated:
            print(f"[venue] WARNING: the shipped default venue profile is unavailable "
                  f"({error}); using the embedded legacy {fallback_len}-type fallback. "
                  f"Restore {p} or install a profile with `set-venue`.",
                  file=sys.stderr)
    except (OSError, ValueError, NameError):
        pass
    return copy.deepcopy(_DEFAULT_VENUE_PROFILE)


BUILTIN_VENUE_PROFILES = {
    DEFAULT_VENUE: _shipped_default_venue_profile(),
    _GENERIC_VENUE_PROFILE["id"]: _GENERIC_VENUE_PROFILE,
}


def _profile_int(value, field: str, problems: list, *, minimum=None, allow_none=True):
    """An optional non-negative integer profile field."""
    if value is None:
        if allow_none:
            return None
        problems.append(f"{field} is required")
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        problems.append(f"{field} must be an integer (got {value!r})")
        return None
    if minimum is not None and value < minimum:
        problems.append(f"{field} must be >= {minimum} (got {value})")
        return None
    return value


def _profile_str_list(value, field: str, problems: list) -> list:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        problems.append(f"{field} must be a list of strings")
        return []
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            problems.append(f"{field} must hold non-empty strings (got {item!r})")
            continue
        out.append(item.strip())
    return out


def _profile_str(value, field: str, problems: list) -> str:
    """A profile field that must be a JSON STRING (F126).

    `str({...})` silently turned a nested object into a Python repr that then
    became an article-type id, a journal name or prompt text. Empty/missing
    values keep their documented defaulting; a non-string is a schema problem.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        problems.append(f"'{field}' must be a string (got {type(value).__name__})")
        return ""
    return value.strip()


def _slugify_article_type(label: str) -> str:
    """`Brief Communication` -> `brief-communication` (an id from a label)."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(label or "").strip().lower()).strip("-")
    return slug or "default"


# ---- The venue's MAIN-TEXT COUNTING CONVENTION (check id M19) -------------
#
# What a venue's word limit MEANS is part of the venue's rule, not a pipeline
# assumption: Nature Biotechnology's Article counts main text with the abstract,
# Methods, references and figure legends excluded, its Brief Communication counts
# 1,000-1,500 words INCLUDING abstract, references and figure legends, and
# Frontiers counts the main body WITH Methods and in-text citations. A counter
# that always stops at Methods under-counts a Frontiers manuscript against
# Frontiers' own number. The profile therefore states, per venue (and per article
# type where the types differ), which section kinds its main-text count EXCLUDES;
# unlisted kinds are inside the count.
#
# `DEFAULT_MAIN_TEXT_EXCLUDES` is NO LONGER a fallback (rule 3): a profile that
# states no convention counts EVERY section, because substituting a named
# journal's section list is "borrowing another type's numbers". The tuple is
# kept only so the legacy-shape comparisons below can recognise the historical
# default when a recorded count used it.
MAIN_TEXT_SECTION_KINDS = ("abstract", "methods", "references", "figure-legends",
                          "acknowledgements", "author-contributions",
                          "data-availability", "competing-interests", "funding",
                          "supplementary", "table-captions", "table-contents")
# Table captions are a caption KIND, not a section heading: a venue states them
# only when it groups them with figure legends (Frontiers' "figure and table
# captions"). The historical default excluded figure legends only, so the new
# kind is opt-in and never changes a profile that does not name it. The same is
# true of `table-contents`: Frontiers' source excludes the CONTENTS of tables
# and boxes, and a profile that does not name it keeps counting cell text (F08).
DEFAULT_MAIN_TEXT_EXCLUDES = tuple(
    kind for kind in MAIN_TEXT_SECTION_KINDS if kind not in ("table-captions", "table-contents"))


def _clean_counting(counting, prefix: str, problems: list):
    """Validate ONE `counting` block (the venue's or an article type's).

    `None` means "this profile states no convention": no convention is
    recorded and every section is counted (the M19 payload names the gap). An
    explicit block MUST state `main_text.excludes`; an empty list is meaningful
    and means "nothing is excluded" (a venue that counts the whole document).
    """
    if counting is None:
        return None
    if not isinstance(counting, dict):
        problems.append(f"{prefix} must be an object, or null for the pipeline's default "
                        f"counting convention (got {type(counting).__name__})")
        return None
    main = counting.get("main_text")
    if not isinstance(main, dict):
        problems.append(f"{prefix}.main_text must be an object stating 'excludes' (the "
                        f"section kinds the venue leaves OUT of its main-text count)")
        return None
    raw = main.get("excludes")
    if not isinstance(raw, list):
        problems.append(f"{prefix}.main_text.excludes must be a list of section kinds "
                        f"({', '.join(MAIN_TEXT_SECTION_KINDS)}); an empty list means "
                        f"nothing is excluded")
        raw = []
    excludes: list = []
    for item in raw:
        kind = str(item or "").strip().lower().replace("_", "-")
        if kind not in MAIN_TEXT_SECTION_KINDS:
            problems.append(f"{prefix}.main_text.excludes entry {item!r} is not a section "
                            f"kind ({', '.join(MAIN_TEXT_SECTION_KINDS)})")
            continue
        if kind in excludes:
            problems.append(f"{prefix}.main_text.excludes lists {kind!r} twice")
            continue
        excludes.append(kind)
    return {"main_text": {"excludes": excludes,
                          "source": _profile_str(
                              main.get("source") or counting.get("source"),
                              f"{prefix}.main_text.source", problems),
                          "note": _profile_str(main.get("note"),
                                               f"{prefix}.main_text.note", problems)}}


def _clean_length_limits(limits, prefix: str, problems: list):
    """Validate ONE `length_limits` block (the venue's or an article type's).

    `None` means "this profile carries no numbers here". That is deliberately
    NOT the same as inheriting another article type's numbers: a Brief
    Communication must never be measured against the Article caps, so a type
    without numbers is reported as counts-only and the stage names the limit
    the venue's own table states.
    """
    if limits is None:
        return None
    if not isinstance(limits, dict):
        problems.append(f"{prefix} must be an object, or null for \"no numbers carried\" "
                        f"(got {type(limits).__name__})")
        return None
    clean = {"source": _profile_str(limits.get("source"), f"{prefix}.source", problems)}
    for key in ("abstract", "main_text"):
        spec = limits.get(key)
        if spec is None:
            spec = {}
        if isinstance(spec, (int, float)) and not isinstance(spec, bool):
            # A bare number = base words, no relaxation. Leaving `relaxation`
            # unset made the pairing validator below reject every such profile
            # ("base and relaxation must be given together"), so the documented
            # shorthand could never load.
            spec = {"base": spec, "relaxation": 1.0}
        if not isinstance(spec, dict):
            problems.append(f"{prefix}.{key} must be an object with 'base' and "
                            f"'relaxation' (or null for both)")
            spec = {}
        base = spec.get("base")
        relaxation = spec.get("relaxation")
        # The per-limit `note` is the profile's own record of the rules this
        # pipeline does NOT model (display-item caps, a reference cap, the
        # provenance of the relaxation). Dropping it here made the note
        # invisible in every normalized limit, so the operator only ever saw
        # the number and never the recorded gap (AGENTS.md rule 3).
        note = _profile_str(spec.get("note"), f"{prefix}.{key}.note", problems)
        if base is None and relaxation is None:
            entry = {"base": None, "relaxation": None}
            if note:
                entry["note"] = note
            clean[key] = entry
            continue
        pairing_error = (base is None) != (relaxation is None)
        base = _profile_int(base, f"{prefix}.{key}.base", problems, minimum=1)
        if relaxation is not None and (isinstance(relaxation, bool)
                                       or not isinstance(relaxation, (int, float))):
            # float(True) is 1.0 and float("1.1") is 1.1: a bool or a numeric
            # string silently changed the enforced rule.
            problems.append(f"{prefix}.{key}.relaxation must be a number >= 1.0 "
                            f"(got {relaxation!r})")
            relaxation = None
        else:
            try:
                relaxation = float(relaxation) if relaxation is not None else None
            except (TypeError, ValueError, OverflowError):
                # float(10**400) raises OverflowError, not ValueError: one
                # syntactically valid profile aborted the whole read-only
                # `set-venue --list` instead of being reported invalid (F122).
                problems.append(f"{prefix}.{key}.relaxation must be a number >= 1.0 "
                                f"(got {relaxation!r})")
                relaxation = None
        if relaxation is not None and not math.isfinite(relaxation):
            # JSON's NaN/Infinity are accepted by json.loads and compare as
            # neither < 1.0 nor > 0, so they slipped through every range check
            # and made length_limits() raise ValueError/OverflowError later.
            problems.append(f"{prefix}.{key}.relaxation must be a finite number >= 1.0 "
                            f"(got {relaxation!r})")
            relaxation = None
        elif relaxation is not None and relaxation < 1.0:
            problems.append(f"{prefix}.{key}.relaxation must be >= 1.0 (got "
                            f"{relaxation:g}); the pipeline only relaxes a limit, never "
                            f"tightens it")
            relaxation = None
        if relaxation is not None and base is not None:
            # A huge but finite relaxation (1e308) passed validation and then
            # overflowed in length_limits(): base*factor became inf and
            # math.floor(inf) raised on every later prompt/status/report call
            # (F123). Reject the unusable product here, where it is a schema
            # problem the listing can name.
            try:
                product = float(base) * float(relaxation)
            except (OverflowError, ValueError):
                product = math.inf
            if not math.isfinite(product):
                problems.append(f"{prefix}.{key}: base * relaxation is not a finite "
                                f"word limit (base={base!r}, relaxation={relaxation!r})")
                relaxation = None
            elif not math.isfinite((float(relaxation) - 1.0) * 100.0):
                # 1e308 x 1 is a finite cap, but the MARGIN PERCENTAGE is inf and
                # round(inf) raised OverflowError in every prompt renderer
                # (F029). Reject it here, where --list can name it.
                problems.append(f"{prefix}.{key}: relaxation {relaxation!r} is too large to "
                                f"express as a finite percentage margin")
                relaxation = None
        if pairing_error:
            problems.append(f"{prefix}.{key}: 'base' and 'relaxation' must be given "
                            f"together (or both null)")
        entry = {"base": base, "relaxation": relaxation}
        # Keep the historical exact shape when there is no note; a profile that
        # records one keeps it.
        if note:
            entry["note"] = note
        clean[key] = entry
    # Distinguish "this type states no cover letter at all" (inherit the
    # default type's, handled in length_limits()) from "this type explicitly
    # states no preference" (min/max null): the README documents the latter as
    # none, so the block must survive normalization with its source intact.
    _cover_raw = limits.get("cover_letter")
    cover_stated = isinstance(_cover_raw, dict)
    cover = _cover_raw if isinstance(_cover_raw, dict) else {}
    if _cover_raw is not None and not isinstance(_cover_raw, dict):
        # `0`/""/[]/false are falsy, so the old `or {}` replaced them BEFORE the
        # isinstance check: the block was silently dropped with no problem and
        # the normalized profile lost the key entirely. An explicit `null` is
        # the documented "no preference" and stays accepted.
        problems.append(f"{prefix}.cover_letter must be an object with 'min' and 'max' "
                        f"(or null for both)")
    cover_min = _profile_int(cover.get("min"), f"{prefix}.cover_letter.min", problems,
                             minimum=0)
    cover_max = _profile_int(cover.get("max"), f"{prefix}.cover_letter.max", problems,
                             minimum=0)
    if cover_min is not None and cover_max is not None and cover_min > cover_max:
        problems.append(f"{prefix}.cover_letter.min ({cover_min}) must not exceed "
                        f"max ({cover_max})")
    cover_total = _profile_int(cover.get("total_max"), f"{prefix}.cover_letter.total_max",
                               problems, minimum=1)
    if cover_total is not None and cover_max is not None and cover_total < cover_max:
        problems.append(f"{prefix}.cover_letter.total_max ({cover_total}) must not be below "
                        f"the persuading-part max ({cover_max})")
    if cover_total is not None and cover_min is not None and cover_total < cover_min:
        # A min-only range (max null) still has to fit inside the total cap:
        # min 300 with total_max 200 states impossible requirements.
        problems.append(f"{prefix}.cover_letter.total_max ({cover_total}) must not be below "
                        f"the persuading-part min ({cover_min})")
    if cover_stated:
        clean["cover_letter"] = {"min": cover_min, "max": cover_max,
                                 "total_max": cover_total,
                                 "source": _profile_str(
                                     cover.get("source"),
                                     f"{prefix}.cover_letter.source", problems)}
    return clean


_CAPTION_CAP_MISSING = object()


def _clean_captions(captions, prefix: str, problems: list):
    """Validate one legend policy block; None means "inherit the venue's"."""
    if captions is None:
        return None
    if not isinstance(captions, dict):
        problems.append(f"{prefix} must be an object, or null to inherit the venue's legend "
                        f"policy (got {type(captions).__name__})")
        return None
    raw_cap = captions.get("default_cap", _CAPTION_CAP_MISSING)
    clean = {
        "published_limit": _profile_int(captions.get("published_limit"),
                                        f"{prefix}.published_limit", problems, minimum=0),
        "default_cap": _profile_int(
            0 if raw_cap is _CAPTION_CAP_MISSING else raw_cap,
            f"{prefix}.default_cap", problems, minimum=0, allow_none=False) or 0,
        "source": _profile_str(captions.get("source"), f"{prefix}.source", problems),
    }
    # An OMITTED key inherits the venue's published limit; an EXPLICIT 0 is
    # the documented "counts only" choice and must survive unchanged.
    if (clean["published_limit"] is not None
            and raw_cap is _CAPTION_CAP_MISSING):
        clean["default_cap"] = clean["published_limit"]
    return clean


# The master-prompt cover-letter preference, used ONLY when a profile configures
# no cover_letter block at any level (selected type, default type, venue).
BUILTIN_COVER_LETTER_PREFERENCE = {
    "min": 300,
    "max": 500,
    "total_max": None,
    "source": ("master-prompt preference (300-500 words in the persuading part); "
               "the profile configures no cover-letter block"),
}

EMPTY_LENGTH_LIMITS = {"source": "", "abstract": {"base": None, "relaxation": None},
                       "main_text": {"base": None, "relaxation": None}}


def _clean_page_budget(raw, prefix: str, problems: list):
    """Validate the venue's optional PAGE-BUDGET block (None = states none).

    AGENTS rule 3: a page budget or a front-page keyword rule is a VENUE rule,
    so it is carried by the profile (with its source) instead of being asserted
    for every venue by the prompt text. `None` means the venue states none: the
    prompts then record the missing rule as a GAP and file no page-budget
    finding. A profile that states a rule must name the document that states it.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append(f"{prefix} must be an object, or null when the venue states no "
                        f"page budget (got {type(raw).__name__})")
        return None
    keywords = raw.get("front_page_keywords")
    if keywords is None:
        keywords = False
    elif not isinstance(keywords, bool):
        problems.append(f"{prefix}.front_page_keywords must be true or false")
        keywords = False
    clean = {
        "front_page_keywords": keywords,
        "cover_letter_max_pages": _profile_int(
            raw.get("cover_letter_max_pages"),
            f"{prefix}.cover_letter_max_pages", problems, minimum=1),
        "source": _profile_str(raw.get("source"), f"{prefix}.source", problems),
    }
    if (clean["front_page_keywords"] or clean["cover_letter_max_pages"] is not None) \
            and not clean["source"]:
        problems.append(f"{prefix}.source is required when the profile states a page "
                        f"budget (a rule must name the venue document that states it)")
    if not clean["front_page_keywords"] and clean["cover_letter_max_pages"] is None:
        return None
    return clean


EMPTY_CAPTIONS = {"published_limit": None, "default_cap": 0, "source": ""}
# The venue's DISPLAY-ITEM rules (the formatter's `policy["tables"]` and
# `policy["figures"]`, rules FMT-TB1..3 / FMT-FG1..3): where a table or a figure
# belongs, which side of it carries its caption, and the items the venue itself
# treats differently. An EMPTY block means "this profile declares no rule for
# that kind" -- the scan then reports none, and no stage is gated on one (a rule
# no level of the authority chain states is never invented). The two blocks have
# the SAME schema, so they share one validator.
DISPLAY_PLACEMENTS = ("end", "inline", "any")
DISPLAY_CAPTION_SIDES = ("before", "after", "any")
EMPTY_TABLES = {"source": "", "note": "", "placement": "", "caption": "", "special": []}
EMPTY_FIGURES = {"source": "", "note": "", "placement": "", "caption": "", "special": []}


def _declares_display_rule(block: dict) -> bool:
    """Does a `tables`/`figures` block state a rule (not just a source/note)?

    A block that carries only a `source`/`note` states no rule, so nothing is
    checked or gated on it; a `placement` or a `caption` value (or a
    special-item entry) is a rule the stages enforce.
    """
    return bool((block or {}).get("placement") or (block or {}).get("caption")
                or (block or {}).get("special"))


def _clean_display_rules(raw, prefix: str, problems: list):
    """Validate one venue TABLE/FIGURE policy block; None means "declares none".

    The block is DATA, exactly like the caption policy: the pipeline renders it
    into the prompts and hands it to the formatter as `policy["tables"]` /
    `policy["figures"]`, and the formatter checks exactly what it states.
    `special` entries exist for the items a publisher genuinely treats
    differently (a Cell Press-style key-resources table that lives inside the
    methods and carries no "Table N." label; a front-matter figure such as a
    graphical abstract that is not part of the numbered figure sequence); each
    entry overrides only the fields it sets.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append(f"{prefix} must be an object, or null when the venue profile declares "
                        f"no rule for that kind (got {type(raw).__name__})")
        return None
    placement = str(raw.get("placement") or "").strip().lower()
    if placement and placement not in DISPLAY_PLACEMENTS:
        problems.append(f"{prefix}.placement {placement!r} is not one of "
                        f"{', '.join(DISPLAY_PLACEMENTS)}")
    caption = str(raw.get("caption") or "").strip().lower()
    if caption and caption not in DISPLAY_CAPTION_SIDES:
        problems.append(f"{prefix}.caption {caption!r} is not one of "
                        f"{', '.join(DISPLAY_CAPTION_SIDES)}")
    specials, seen = [], set()
    raw_special = raw.get("special")
    # `special` is profile DATA and must be a list of entries. Iterating a
    # scalar (e.g. "special": 5) raised TypeError out of `setup` instead of the
    # documented profile refusal; the batch validator reports it and the rest
    # of the profile is still checked.
    if raw_special is not None and not isinstance(raw_special, list):
        problems.append(f"{prefix}.special must be a list of objects, or null "
                        f"(got {type(raw_special).__name__})")
        raw_special = []
    for i, entry in enumerate(raw_special or []):
        if not isinstance(entry, dict):
            problems.append(f"{prefix}.special[{i}] must be an object")
            continue
        match = str(entry.get("match") or "").strip()
        if not match:
            problems.append(f"{prefix}.special[{i}].match is required (a regular expression "
                            f"over the item's context: the text above it, its section heading "
                            f"or, for a table, its first-row header)")
            continue
        try:
            re.compile(match)
        except (re.error, RecursionError, OverflowError) as e:
            problems.append(f"{prefix}.special[{i}].match {match!r} is not a regular "
                            f"expression: {e}")
        if match.lower() in seen:
            problems.append(f"{prefix}.special: duplicate match {match!r}")
        seen.add(match.lower())
        s_placement = str(entry.get("placement") or "").strip().lower()
        if s_placement and s_placement not in DISPLAY_PLACEMENTS:
            problems.append(f"{prefix}.special[{i}].placement {s_placement!r} is not one of "
                            f"{', '.join(DISPLAY_PLACEMENTS)}")
        s_caption = str(entry.get("caption") or "").strip().lower()
        if s_caption and s_caption not in DISPLAY_CAPTION_SIDES + ("none",):
            problems.append(f"{prefix}.special[{i}].caption {s_caption!r} is not one of "
                            f"{', '.join(DISPLAY_CAPTION_SIDES + ('none',))}")
        specials.append({"match": match, "placement": s_placement, "caption": s_caption,
                         "source": _profile_str(
                             entry.get("source"), f"{prefix}.special[{i}].source", problems),
                         "note": _profile_str(
                             entry.get("note"), f"{prefix}.special[{i}].note", problems)})
    return {"source": _profile_str(raw.get("source"), f"{prefix}.source", problems),
            "note": _profile_str(raw.get("note"), f"{prefix}.note", problems),
            "placement": placement if placement in DISPLAY_PLACEMENTS else "",
            "caption": caption if caption in DISPLAY_CAPTION_SIDES else "",
            "special": specials}


def normalize_venue_profile(data, origin: str = "<builtin>") -> dict:
    """Validate a venue profile and fill its defaults, or raise VenueProfileError.

    The schema is documented in `venue_profiles/README.md`. Everything the
    pipeline reads is validated here, once, at the boundary: a profile that
    passes is safe for every stage to consume, and a profile that does not is
    reported with every problem it has (not just the first one).
    """
    if not isinstance(data, dict):
        raise VenueProfileError(f"{origin}: a venue profile must be a JSON object "
                                f"(got {type(data).__name__})")
    problems: list = []
    out = copy.deepcopy(data)

    venue_id = str(out.get("id") or "").strip().lower()
    if not venue_id:
        problems.append("'id' is required (a short slug, e.g. \"nature-biotechnology\")")
    elif not VENUE_ID_RE.match(venue_id):
        problems.append(f"'id' {venue_id!r} is not a slug: letters, digits, '.', '_', '+', "
                        f"'-' only")
    label = _profile_str(out.get("label"), "label", problems)
    if not label:
        label = venue_id or "(unnamed venue)"
    short = _profile_str(out.get("short"), "short", problems) or label
    article_type = (_profile_str(out.get("article_type"), "article_type", problems)
                    or "Article")

    # ---- the venue's ARTICLE TYPES -------------------------------------
    # A venue publishes several content types, each with its own limits
    # (Article, Brief Communication, Review, Resource, Analysis, Matters
    # Arising, ...). The profile carries them as a table; a submission selects
    # one (`setup --article-type`, `set-article-type`), and a type whose numbers
    # the profile does not carry is reported as counts-only rather than being
    # measured against another type's caps. A profile written in the older,
    # single-type shape (top-level `article_type`/`length_limits`/`captions`)
    # is read as a one-entry table, so it keeps exactly its old behaviour.
    explicit_article_types = out.get("article_types") is not None
    types_raw = out.get("article_types")
    if types_raw is None:
        types_raw = [{"id": _slugify_article_type(article_type), "label": article_type,
                      "length_limits": out.get("length_limits"),
                      "captions": out.get("captions")}]
    elif not isinstance(types_raw, list) or not types_raw:
        problems.append("'article_types' must be a non-empty list of objects "
                        "(or absent for a single-type profile)")
        types_raw = [{"id": "default", "label": article_type}]
    clean_types = []
    seen_types = set()
    for i, entry in enumerate(types_raw):
        if not isinstance(entry, dict):
            problems.append(f"article_types[{i}] must be an object")
            continue
        entry_label = _profile_str(entry.get("label"), f"article_types[{i}].label",
                                   problems)
        type_id = (str(entry.get("id") or "").strip().lower()
                   or _slugify_article_type(entry_label))
        if not VENUE_ID_RE.match(type_id):
            problems.append(f"article_types[{i}].id {type_id!r} is not a slug: letters, "
                            f"digits, '.', '_', '+', '-' only")
        if type_id in seen_types:
            problems.append(f"article_types: duplicate id {type_id!r}")
        seen_types.add(type_id)
        _entry_limits = entry.get("length_limits")
        _entry_cover = (_entry_limits.get("cover_letter")
                        if isinstance(_entry_limits, dict) else None)
        clean_types.append({
            "id": type_id,
            "label": entry_label or type_id,
            "source": _profile_str(entry.get("source"),
                                    f"article_types[{i}].source", problems),
            "length_limits": _clean_length_limits(entry.get("length_limits"),
                                                  f"article_types[{type_id}].length_limits",
                                                  problems),
            "captions": _clean_captions(entry.get("captions"),
                                        f"article_types[{type_id}].captions", problems),
            "counting": _clean_counting(entry.get("counting"),
                                        f"article_types[{type_id}].counting", problems),
            "_cover_total_given": (isinstance(_entry_cover, dict)
                                   and "total_max" in _entry_cover),
        })
    if not clean_types:
        clean_types = [{"id": "default", "label": article_type, "source": "",
                        "length_limits": None, "captions": None, "counting": None}]
    default_type_id = (str(out.get("default_article_type") or "").strip().lower()
                       or clean_types[0]["id"])
    type_ids = [t["id"] for t in clean_types]
    if default_type_id not in type_ids:
        problems.append(f"default_article_type {default_type_id!r} is not one of the article "
                        f"types ({', '.join(type_ids)})")
        default_type_id = clean_types[0]["id"]
    default_entry = next(t for t in clean_types if t["id"] == default_type_id)
    # The top-level fields stay the DEFAULT type's data: a reader that only knows
    # the pre-article-type shape (an older tool, a hand-written config) sees
    # exactly what it saw before, and `set-article-type` re-points the accessors.
    # A venue-level `captions`/`length_limits.cover_letter` block written NEXT TO
    # an article_types table is the venue-wide fallback: a default type that
    # states neither block inherits it (the README calls the legend policy and
    # the cover-letter preference "per venue"), instead of silently dropping it.
    top_captions = _clean_captions(out.get("captions"), "captions", problems) \
        if explicit_article_types else None
    top_limits = _clean_length_limits(out.get("length_limits"), "length_limits",
                                      problems) if explicit_article_types else None
    # A venue-level abstract/main-text block written next to an article_types
    # table populates ONLY the default type. A default type that states no
    # number for a section inherits the top-level one; a NON-default type never
    # borrows it (the README's "a type with null bases carries no numbers" --
    # the stages name the venue's own table limit instead). The old comment
    # called this a venue-wide fallback and promised every type the numbers,
    # which the code never did (F176).
    if top_limits is not None:
        _type_limits = default_entry.get("length_limits")
        if not isinstance(_type_limits, dict):
            _type_limits = {"source": "",
                            "abstract": {"base": None, "relaxation": None},
                            "main_text": {"base": None, "relaxation": None}}
            default_entry["length_limits"] = _type_limits
        # The top-level block's `source` is the citation for the numbers it
        # supplies. The synthesized block used to start with source "" and
        # `length_limits_source` fell back to the type's label, so the accepted
        # venue-level source was silently dropped whenever a table was present
        # (F37). A source the type states itself still wins.
        if not str(_type_limits.get("source") or "").strip() \
                and str(top_limits.get("source") or "").strip():
            _type_limits["source"] = top_limits["source"]
        for _section in ("abstract", "main_text"):
            _type = _type_limits.get(_section) or {}
            _top = top_limits.get(_section) or {}
            if (_type.get("base") is None and _type.get("relaxation") is None
                    and (_top.get("base") is not None
                         or _top.get("relaxation") is not None)):
                _type_limits[_section] = copy.deepcopy(_top)
    if default_entry["captions"] is not None:
        clean_captions = copy.deepcopy(default_entry["captions"])
    elif top_captions is not None:
        clean_captions = copy.deepcopy(top_captions)
    else:
        clean_captions = copy.deepcopy(EMPTY_CAPTIONS)
    if default_entry["length_limits"] is not None:
        clean_limits = copy.deepcopy(default_entry["length_limits"])
        if ("cover_letter" not in clean_limits and top_limits is not None
                and "cover_letter" in top_limits):
            clean_limits["cover_letter"] = copy.deepcopy(top_limits["cover_letter"])
    else:
        clean_limits = copy.deepcopy(EMPTY_LENGTH_LIMITS)
        if top_limits is not None and "cover_letter" in top_limits:
            clean_limits["cover_letter"] = copy.deepcopy(top_limits["cover_letter"])
    # A profile that carries BOTH a top-level `length_limits` and a
    # `article_types` table may state different caps for the same section. The
    # article type wins (it is the selected type's own table), but silently
    # dropping the top-level numbers left the operator with no report that the
    # profile says two things (F160).
    if top_limits is not None and default_entry["length_limits"] is not None:
        for _section in ("abstract", "main_text"):
            _top = top_limits.get(_section) or {}
            _type = default_entry["length_limits"].get(_section) or {}
            # Only TWO STATED numbers can conflict; `null` means "this block
            # carries no number", so a top-level value is not contradicted by a
            # type that states none (and a hand-edited top-level value must keep
            # loading, as the documented snapshot/re-record path expects).
            _top_base, _type_base = _top.get("base"), _type.get("base")
            if _top_base is not None and _type_base is not None \
                    and (_top_base, _top.get("relaxation")) != (
                        _type_base, _type.get("relaxation")):
                problems.append(
                    f"length_limits.{_section} "
                    f"(base={_top.get('base')!r}, relaxation={_top.get('relaxation')!r}) "
                    f"conflicts with article_types[{default_type_id}].length_limits."
                    f"{_section} (base={_type.get('base')!r}, "
                    f"relaxation={_type.get('relaxation')!r}); the article type's value is "
                    f"the one applied -- make the two blocks agree or remove the "
                    f"top-level number")

    # The cover-letter preference, its total_max and the legend policy are per
    # venue: a type that states a PARTIAL cover_letter block (min/max but no
    # total_max) inherits the default type's total_max instead of silently
    # dropping the venue's TOTAL-content cap. An explicitly stated total_max
    # (including null) stays authoritative.
    _default_cover = clean_limits.get("cover_letter") if isinstance(clean_limits, dict) else None
    if isinstance(_default_cover, dict) and _default_cover.get("total_max") is not None:
        for _t in clean_types:
            _lim = _t.get("length_limits")
            if _t is default_entry or not isinstance(_lim, dict):
                continue
            _cov = _lim.get("cover_letter")
            if isinstance(_cov, dict) and not _t.get("_cover_total_given"):
                _cov["total_max"] = _default_cover.get("total_max")
    for _t in clean_types:
        _t.pop("_cover_total_given", None)

    journals = _profile_str_list(out.get("journals"), "journals", problems)
    aliases = _profile_str_list(out.get("journal_aliases"), "journal_aliases", problems)
    patterns = _profile_str_list(out.get("journal_patterns"), "journal_patterns", problems)
    for pat in patterns:
        try:
            re.compile(pat)
        except (re.error, RecursionError, OverflowError) as e:
            problems.append(f"journal_patterns entry {pat!r} is not a regular expression: {e}")
    prompt = out.get("prompt")
    if prompt is None:
        prompt = {}
    elif not isinstance(prompt, dict):
        problems.append("'prompt' must be an object")
        prompt = {}
    submission = out.get("submission")
    if submission is None:
        submission = {}
    elif not isinstance(submission, dict):
        problems.append("'submission' must be an object")
        submission = {}
    pdf_accepted = submission.get("pdf_accepted")
    if pdf_accepted is not None and not isinstance(pdf_accepted, bool):
        problems.append(f"submission.pdf_accepted must be true, false or null (got "
                        f"{pdf_accepted!r})")
        pdf_accepted = None
    # `accepts_any_journal` is a boolean too: `bool("false")` is True, so a
    # hand-written/custom profile with the string "false" silently accepted ANY
    # journal (F58). A missing value keeps its historical false default.
    accepts_any_journal = out.get("accepts_any_journal", False)
    if not isinstance(accepts_any_journal, bool):
        problems.append(f"accepts_any_journal must be true or false (got "
                        f"{accepts_any_journal!r})")
        accepts_any_journal = False
    # Validate `formats` BEFORE the single raise below: this call appends its
    # problems, and after the raise nothing it appends would ever be seen (an
    # invalid string silently became an empty list instead of failing).
    formats = _profile_str_list(submission.get("formats"), "submission.formats",
                                problems) or []
    # Validate the remaining scalar string fields HERE: the single schema raise
    # below happens before the clean_prompt/result construction, so a
    # non-string default_journal/pdf_note/prompt.* used to be silently
    # stringified instead of reported (F126).
    _profile_str(out.get("default_journal"), "default_journal", problems)
    _profile_str(submission.get("pdf_note"), "submission.pdf_note", problems)
    for _prompt_key in ("subject", "editor", "requirements",
                        "requirement_authority", "guidelines_source"):
        _profile_str(prompt.get(_prompt_key), f"prompt.{_prompt_key}", problems)
    # Another publisher's block headings ("Lead contact", "Key resources", ...)
    # are DATA a venue declares, never pipeline knowledge: the formatter reads
    # this list through `venue_containers()` and its own default is empty.
    foreign = _profile_str_list(out.get("foreign_container_headings"),
                                "foreign_container_headings", problems) or []
    # Another publisher's boilerplate phrases (FMT-L1): same contract as the
    # foreign container headings -- profile DATA, empty by default, never a
    # phrase list the engine invents.
    leftover = _profile_str_list(out.get("leftover_phrases"),
                                 "leftover_phrases", problems) or []
    # The venue's display-item numbering convention (FMT-O1). "" = the profile
    # states none, which means the scan reports no ordering row.
    numbering = str(out.get("numbering") or "").strip().lower()
    if numbering and numbering not in ("citation", "none"):
        problems.append(f"numbering must be 'citation' or 'none' (got {numbering!r})")
        numbering = ""
    # The reference-entry policy (FMT-R5): only `flag_preprints` today, so a
    # venue that accepts preprints without comment sets it false/absent.
    references_in = out.get("references")
    clean_references = {}
    if references_in is not None and not isinstance(references_in, dict):
        problems.append("references must be an object or null")
    elif isinstance(references_in, dict):
        flag = references_in.get("flag_preprints")
        if flag is not None and not isinstance(flag, bool):
            problems.append("references.flag_preprints must be true, false or null")
        else:
            clean_references["flag_preprints"] = bool(flag)
    clean_tables = _clean_display_rules(out.get("tables"), "tables", problems)
    clean_figures = _clean_display_rules(out.get("figures"), "figures", problems)
    # The venue's M19 main-text counting convention (which section kinds its
    # word limit leaves out); a type entry may state its own, because one
    # venue's types can count differently (NBT Article vs Brief Communication).
    clean_counting = _clean_counting(out.get("counting"), "counting", problems)
    # The profile's own provenance map (C15 preserves it): a non-object value
    # is a malformed field like any other and must be reported, not dropped.
    raw_sources = out.get("sources")
    if raw_sources is not None and not isinstance(raw_sources, dict):
        problems.append("'sources' must be an object of name -> URL/string (the profile's "
                        "provenance map); got " + type(raw_sources).__name__)

    # The venue's own raster-resolution floor (FMT-IM4). Like figure_text, it is
    # a measured rule with a source, and a profile that states none gets no gate.
    image_dpi_raw = out.get("image_dpi")
    clean_image_dpi = {}
    if image_dpi_raw is not None:
        if not isinstance(image_dpi_raw, dict):
            problems.append("'image_dpi' must be an object")
        else:
            # A present block DECLARES the rule: min_dpi is required even when
            # the object is empty (an empty one used to mean "no rule").
            _dpi = image_dpi_raw.get("min_dpi")
            if _dpi is None:
                problems.append("image_dpi.min_dpi is required when the block is present")
                min_dpi = 0
            elif isinstance(_dpi, bool) or not isinstance(_dpi, (int, float)):
                problems.append("image_dpi.min_dpi must be a number")
                min_dpi = 0
            else:
                try:
                    min_dpi = float(_dpi)
                except (OverflowError, ValueError, TypeError):
                    # A JSON integer need not be finite/representable: a
                    # 400-digit number is a VALID JSON number but `float()`
                    # raises OverflowError. Report it as a profile problem
                    # instead of aborting the whole listing/load (F04).
                    min_dpi = 0
            if not math.isfinite(min_dpi) or min_dpi <= 0:
                problems.append("image_dpi.min_dpi must be a finite number > 0 when the "
                                "block is present")
            else:
                clean_image_dpi = {"min_dpi": min_dpi,
                                   "source": _profile_str(
                                       image_dpi_raw.get("source"),
                                       "image_dpi.source", problems)}
    # The venue's own figure-type minimum (FMT-IM6). It is a measured rule with
    # a source, not a pipeline default: a profile that does not state it gets no
    # gate. Validate it here so a typo cannot silently disable the rule.
    figure_text_raw = out.get("figure_text")
    clean_figure_text = {}
    if figure_text_raw is not None:
        if not isinstance(figure_text_raw, dict):
            problems.append("'figure_text' must be an object")
        else:
            _pt = figure_text_raw.get("min_pt")
            if _pt is None:
                problems.append("figure_text.min_pt is required when the block is present")
                min_pt = 0
            elif isinstance(_pt, bool) or not isinstance(_pt, (int, float)):
                problems.append("figure_text.min_pt must be a number")
                min_pt = 0
            else:
                try:
                    min_pt = float(_pt)
                except (OverflowError, ValueError, TypeError):
                    min_pt = 0
            if not math.isfinite(min_pt) or min_pt <= 0:
                problems.append("figure_text.min_pt must be a finite number > 0 when the "
                                "block is present")
            else:
                clean_figure_text = {
                    "min_pt": min_pt,
                    "source": _profile_str(
                        figure_text_raw.get("source"),
                        "figure_text.source", problems),
                }

    # The venue's OWN sentence/paragraph length limits (FMT-T9c/FMT-T9i).
    # They are profile DATA like the table/figure rules: a profile that states
    # none gets an advisory policy gap, never an invented finding. Validate the
    # block here so a typo cannot silently switch a declared bar off, and keep
    # the shape `_venue_style_limits` reads.
    style_limits_raw = out.get("style_limits")
    clean_style_limits = {}
    if style_limits_raw is not None:
        if not isinstance(style_limits_raw, dict):
            problems.append("'style_limits' must be an object")
        elif style_limits_raw:
            bars_raw = style_limits_raw.get("sentence_words")
            clean_bars = {}
            if bars_raw is not None:
                if not isinstance(bars_raw, dict):
                    problems.append("style_limits.sentence_words must be an object")
                else:
                    for kind, value in bars_raw.items():
                        if str(kind).strip().lower() not in (
                                "front", "abstract", "body", "methods", "legend",
                                "refs", "heading"):
                            # A typo silently disabled the declared bar: the
                            # scanner looks the key up by its own section kind.
                            problems.append(
                                f"style_limits.sentence_words.{kind} is not a scanner "
                                f"section kind (front/abstract/body/methods/legend/"
                                f"refs/heading)")
                            continue
                        # A real integer, not bool/float/str: int(True) is 1
                        # word, int('40') is 40 and int(40.9) silently truncates.
                        if isinstance(value, bool) or not isinstance(value, int):
                            problems.append(
                                f"style_limits.sentence_words.{kind} must be an integer")
                            continue
                        words = value
                        if words <= 0:
                            problems.append(
                                f"style_limits.sentence_words.{kind} must be > 0")
                            continue
                        # Store the scanner's own (lowercase) spelling: the
                        # lookup is by section kind, so "Body" must not pass
                        # validation while never applying.
                        clean_bars[str(kind).strip().lower()] = words
            cap_raw = style_limits_raw.get("paragraph_words")
            cap = 0
            if cap_raw is not None:
                if isinstance(cap_raw, bool) or not isinstance(cap_raw, int):
                    problems.append("style_limits.paragraph_words must be an integer")
                    cap = 0
                else:
                    cap = cap_raw
                    if cap <= 0:
                        problems.append(
                            "style_limits.paragraph_words must be > 0 when the block "
                            "is present")
                        cap = 0
            if clean_bars:
                clean_style_limits["sentence_words"] = clean_bars
            if cap > 0:
                clean_style_limits["paragraph_words"] = cap

    # Validate the page budget BEFORE the raise: `_clean_page_budget` appends
    # its problems to the same list, so calling it inside the return expression
    # (after the check) silently accepted a malformed block.
    clean_page_budget = _clean_page_budget(out.get("page_budget"), "page_budget",
                                           problems)
    # Validate `description` BEFORE the single raise: it used to be normalized
    # only while building `result` (after the raise), so a non-string value
    # appended its problem to a discarded list and became an empty description.
    description = _profile_str(out.get("description"), "description", problems)
    if problems:
        raise VenueProfileError(f"{origin}: " + "; ".join(problems))

    clean_prompt = {}
    for _key, _default in (
            ("subject", f"a {label} manuscript submission"),
            ("editor", f"a {label} editor or reviewer"),
            ("requirements", f"the {label} author guidelines and submission requirements"),
            ("requirement_authority", label),
            ("guidelines_source", f"the current {label} author guidelines")):
        clean_prompt[_key] = (_profile_str(prompt.get(_key), f"prompt.{_key}", problems)
                              or _default)
    # The profile's own provenance: SKILL.md points the sessions at it ("the
    # profile's own `sources` field names where its numbers come from"), and
    # the rebuilt return value used to drop the key, so a stage reading the
    # profile through VenueProfile.data could not name the guideline it used.
    # The README promises the map is "carried through the loader unchanged":
    # `str(v)` turned a nested list/dict value into an unparseable Python repr,
    # so values (not just keys) are preserved here (F186).
    clean_sources = ({str(k): copy.deepcopy(v) for k, v in raw_sources.items()}
                     if isinstance(raw_sources, dict) else {})
    result = {
        "id": venue_id,
        "label": label,
        "short": short,
        "sources": clean_sources,
        "description": description,
        "article_type": default_entry["label"],
        "article_type_id": default_type_id,
        "default_article_type": default_type_id,
        "article_types": clean_types,
        "journals": journals,
        "journal_aliases": aliases,
        "journal_patterns": patterns,
        "accepts_any_journal": accepts_any_journal,
        "default_journal": _profile_str(out.get("default_journal"),
                                          "default_journal", problems),
        "length_limits": clean_limits,
        "counting": clean_counting,
        "captions": clean_captions,
        "page_budget": clean_page_budget,
        "tables": clean_tables or copy.deepcopy(EMPTY_TABLES),
        "figures": clean_figures or copy.deepcopy(EMPTY_FIGURES),
        "foreign_container_headings": foreign,
        "leftover_phrases": leftover,
        "numbering": numbering,
        "references": clean_references,
        "style_limits": clean_style_limits,
        "submission": {
            "pdf_accepted": pdf_accepted,
            "formats": formats,
            "pdf_note": _profile_str(submission.get("pdf_note"),
                                       "submission.pdf_note", problems),
        },
        "prompt": clean_prompt,
    }
    # A profile that states no measured rule omits the key entirely. Emitting
    # `{}` made a re-validation (set-venue --profile, archive inheritance) see a
    # PRESENT-but-empty block, which F116 now correctly rejects.
    if clean_figure_text:
        result["figure_text"] = clean_figure_text
    if clean_image_dpi:
        result["image_dpi"] = clean_image_dpi
    return result


class VenueProfile:
    """A validated venue profile plus where it came from.

    Every stage reads the venue through this object: the prompt text, the
    length limits and the caption policy are all derived from the profile's own
    fields, so adding a venue means adding a JSON document, not a branch in the
    pipeline.
    """

    def __init__(self, data, origin: str = "<builtin>", path=None,
                 article_type_id: str = None):
        self.data = normalize_venue_profile(data, origin)
        self.origin = origin
        self.path = Path(path) if path is not None else None
        self.article_type_id = self._known_type(article_type_id) or \
            self.data["default_article_type"]

    # ---- article types ----
    def _type_entry(self, type_id: str = None) -> dict:
        wanted = str(type_id if type_id is not None else self.article_type_id).strip().lower()
        for entry in self.data["article_types"]:
            if entry["id"] == wanted:
                return entry
        return self.data["article_types"][0]

    def _default_type_entry(self) -> dict:
        return self._type_entry(self.data["default_article_type"])

    def _known_type(self, type_id) -> str:
        """The slug of `type_id` when the profile has it, else ""."""
        wanted = str(type_id or "").strip().lower()
        return wanted if any(t["id"] == wanted for t in self.data["article_types"]) else ""

    def article_type_ids(self) -> list:
        return [t["id"] for t in self.data["article_types"]]

    def article_types(self) -> list:
        """[(id, label, carries_numbers), ...] in profile order, for --list."""
        return [(entry["id"], entry["label"], self.carries_article_numbers(entry["id"]))
                for entry in self.data["article_types"]]

    def carries_article_numbers(self, type_id: str = None) -> bool:
        """Does the profile state abstract/main-text numbers for `type_id`?

        A type entry that is absent, null, or declares only null bases carries
        NO numbers: the stages then count and name the venue's own limit instead
        of being measured against another type's caps.
        """
        limits = self._type_entry(type_id).get("length_limits") or {}
        return any((limits.get(key) or {}).get("base") is not None
                   or (limits.get(key) or {}).get("relaxation") is not None
                   for key in ("abstract", "main_text"))

    def with_article_type(self, type_id) -> "VenueProfile":
        """The same venue with another article type selected.

        The type's own numbers (or its deliberate absence of numbers) drive the
        M19 caps, the caption policy and the prompt prose from here on; the
        venue-level cover-letter preference and legend policy still apply.
        """
        wanted = self._known_type(type_id) or None
        if wanted is None:
            wanted = str(type_id or "").strip().lower()
            raise VenueProfileError(
                f"unknown article type {type_id!r} for venue {self.id!r} "
                f"(available: {', '.join(self.article_type_ids())})")
        if wanted == self.article_type_id:
            return self
        clone = copy.copy(self)
        clone.article_type_id = wanted
        return clone

    # ---- identity ----
    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def label(self) -> str:
        return self.data["label"]

    @property
    def short(self) -> str:
        return self.data["short"]

    @property
    def description(self) -> str:
        return self.data["description"]

    @property
    def article_type(self) -> str:
        return self._type_entry()["label"]

    @property
    def article_type_source(self) -> str:
        return self._type_entry().get("source") or ""

    @property
    def default_journal(self) -> str:
        return self.data["default_journal"]

    @property
    def prompt(self) -> dict:
        return self.data["prompt"]

    @property
    def captions(self) -> dict:
        entry = self._type_entry()
        if entry.get("captions") is not None:
            return entry["captions"]
        default = self._default_type_entry()
        return default.get("captions") or self.data.get("captions") or EMPTY_CAPTIONS

    @property
    def caption_default(self) -> int:
        return int(self.captions.get("default_cap") or 0)

    @property
    def counting(self) -> dict:
        """The M19 main-text counting convention for the SELECTED article type.

        A type entry that states no convention inherits the profile-level block.
        A profile that states none gets NO convention at all: the whole document
        is counted and the block says so, with `source` empty and an explicit
        `note`. Substituting a named journal's section list here was a rule 3
        violation ("never hard-codes a journal, borrows another type's numbers";
        an absent rule is COUNTED AND NAMED as a gap) -- and it was invisible,
        because the count still looked authoritative. `excludes` lists the
        section kinds left OUT of the count; every other kind is inside it.
        """
        entry = self._type_entry()
        block = entry.get("counting")
        if block is None:
            block = self.data.get("counting")
        if block is None:
            return {"main_text": {"excludes": [],
                                  "source": "",
                                  "note": "no counting convention is recorded for this "
                                          "venue/article type: every section is counted "
                                          "(the pipeline does not borrow another venue's "
                                          "rule)"}}
        return copy.deepcopy(block)

    @property
    def records_counting_convention(self) -> bool:
        """Does this profile/article type state which sections its count leaves out?"""
        entry = self._type_entry()
        if entry.get("counting") is not None:
            return True
        return self.data.get("counting") is not None

    def main_text_excludes(self) -> list:
        """The section kinds this venue/article type leaves OUT of its count."""
        return list((self.counting.get("main_text") or {}).get("excludes") or [])

    @property
    def tables(self) -> dict:
        """The venue's table rule (EMPTY_TABLES when the profile declares none)."""
        return self.data.get("tables") or EMPTY_TABLES

    @property
    def figures(self) -> dict:
        """The venue's figure rule (EMPTY_FIGURES when the profile declares none)."""
        return self.data.get("figures") or EMPTY_FIGURES

    @property
    def declares_table_rule(self) -> bool:
        """Does this profile state where captioned tables belong, and how?"""
        return _declares_display_rule(self.tables)

    @property
    def declares_figure_rule(self) -> bool:
        """Does this profile state where captioned figures belong, and how?"""
        return _declares_display_rule(self.figures)

    @property
    def length_limits_source(self) -> str:
        entry = self._type_entry()
        limits = entry.get("length_limits") or {}
        source = limits.get("source") or entry.get("source")
        if source:
            return source
        if entry["length_limits"] is None:
            return (f"{self.label} submission rules ({entry['label']}: this profile carries no "
                    f"numbers for that article type -- the stage names the venue's own limit)")
        return f"{self.label} submission rules ({entry['label']})"

    def to_dict(self) -> dict:
        return copy.deepcopy(self.data)

    def length_limits(self) -> dict:
        """The M19 caps, in the shape the code-side scan and the prompts use.

        Abstract and main text come from the SELECTED article type (a type the
        profile carries no numbers for has `cap: None`, never another type's
        cap); the cover-letter preference is venue-level, so a type entry that
        does not state one inherits the default type's.
        """
        raw = self._type_entry().get("length_limits") or {}

        def spec(key: str) -> dict:
            block = raw.get(key) or {}
            base = block.get("base")
            relaxation = block.get("relaxation")
            cap = (lenient_word_limit(base, relaxation)
                   if base is not None and relaxation is not None else None)
            # The public shape stays (base, relaxation, cap): it is asserted
            # exactly by the length/config suites. The profile's own `note`
            # (the rules this pipeline does NOT model) is preserved in the
            # stored profile and read through length_limit_note().
            return {"base": base, "relaxation": relaxation, "cap": cap}

        # Inherit only when the type does not state a cover-letter block at
        # all; an explicit block with null min/max MEANS "none" (the README's
        # schema), so it must not be replaced by the default type's preference.
        cover = raw.get("cover_letter")
        if cover is None:
            cover = ((self._default_type_entry().get("length_limits") or {})
                     .get("cover_letter"))
        if cover is None:
            cover = (self.data.get("length_limits") or {}).get("cover_letter")
        if cover is None:
            # README: when the profile configures no cover-letter block at all,
            # the built-in 300-500-word persuading-part preference applies (the
            # same fallback count_words.py uses). An explicit block with null
            # min/max still means "none" and is NOT replaced.
            cover = BUILTIN_COVER_LETTER_PREFERENCE
        cover = cover or {}
        return {"abstract": spec("abstract"),
                "main text": spec("main_text"),
                "cover letter": {"min": cover.get("min"), "max": cover.get("max"),
                                 "total_max": cover.get("total_max"),
                                 "source": cover.get("source") or ""}}

    def length_limit_note(self, key: str) -> str:
        """The profile's own note for one LIMIT ("" when it carries none).

        The note records rules the source states that this pipeline does not
        model (display-item caps, a reference cap) and the provenance of a
        relaxation. It is kept in the normalized profile data and rendered as a
        recorded gap by the M19 cap clause and `status`; it is not part of the
        numeric `length_limits()` shape.
        """
        block = (self._type_entry().get("length_limits") or {}).get(key) or {}
        return str(block.get("note") or "").strip()

    def known_journals(self) -> list:
        return list(self.data["journals"]) + list(self.data["journal_aliases"])

    def journal_matches(self, journal: str) -> bool:
        """Does `journal` name a journal this profile claims to describe?

        A profile that accepts any journal, or declares no journal names and no
        patterns, never fails this test (it makes no claim to check).
        """
        name = str(journal or "").strip()
        if not name or self.data["accepts_any_journal"]:
            return True
        if not self.known_journals() and not self.data["journal_patterns"]:
            return True
        key = _journal_key(name)
        if key and key in {_journal_key(j) for j in self.known_journals()}:
            return True
        for pat in self.data["journal_patterns"]:
            try:
                if re.search(pat, name, re.IGNORECASE):
                    return True
            except re.error:            # pragma: no cover -- validated on load
                continue
        return False

    def describe_origin(self) -> str:
        return f"{self.origin}" + (f" ({self.path})" if self.path is not None else "")


def venue_profile_search_dirs(root=None) -> list:
    """Where venue profiles are looked up, in precedence order.

    A root-local profile (written by `set-venue --profile`, or edited by hand)
    wins over the copy shipped with the script that is running.
    """
    dirs = []
    if root is not None:
        dirs.append(Path(root) / VENUE_PROFILES_DIRNAME)
    try:
        script_dir = Path(__file__).resolve().parent
    except (NameError, OSError):        # pragma: no cover -- __file__ always set here
        script_dir = None
    if script_dir is not None and script_dir / VENUE_PROFILES_DIRNAME not in dirs:
        dirs.append(script_dir / VENUE_PROFILES_DIRNAME)
    return dirs


def available_venue_profiles(root=None) -> dict:
    """Every venue profile this pipeline can see: FILE-NAME id -> descriptor.

    Resolution is by file name (`load_venue_profile`), so the listing is too: a
    profile is shown under the id `set-venue <id>` will actually accept. A file
    whose JSON declares a different internal id is listed under its file name
    with a `note`; the declared id is carried by `VenueProfile` only after the
    file-name override, because the README makes the file name authoritative.

    Root-local files win over shipped files of the same file name, and both win
    over the built-in copies. A file that does not parse or does not validate is
    listed with its `error` instead of being silently ignored, because
    `set-venue --list` is where the operator finds out why an id is missing.
    """
    found: dict = {}
    declared_owner: dict = {}
    seen_dirs = set()
    for d in venue_profile_search_dirs(root):
        if not d.is_dir():
            continue
        try:
            dir_key = str(Path(d).resolve())
        except OSError:                                       # pragma: no cover -- d exists
            dir_key = str(d)
        if dir_key in seen_dirs:
            continue
        seen_dirs.add(dir_key)
        for path in sorted(d.glob(f"*{VENUE_PROFILE_SUFFIX}")):
            key = path.stem.lower()
            if key in found and Path(str(found[key].get("path") or "")).parent != path.parent:
                # The same FILE NAME in a lower-precedence directory is the
                # normal post-setup state: the root carries a frozen copy and
                # the checkout carries the shipped one. The root copy wins.
                continue
            origin = f"root: {d}" if root is not None and \
                Path(d) == Path(root) / VENUE_PROFILES_DIRNAME else f"shipped: {d}"
            # `path.read_text()` here had no regular-file/symlink refusal, no
            # size cap and no O_NONBLOCK: a FIFO named `*.json` blocked
            # `set-venue --list`, `status` and every prompt command forever, and
            # a multi-GB profile was read whole before validation (F32). Use the
            # same bounded, no-follow reader the state loader uses, and list a
            # refused entry as INVALID instead of following/blocking on it.
            data = read_json(path, revive=False)
            if data is None:
                found.setdefault(key, {"id": key, "label": key,
                                       "error": f"{path}: not readable JSON (missing, a "
                                                f"symlink/FIFO/device, over the size budget, or "
                                                f"malformed)",
                                       "origin": origin, "path": str(path)})
                continue
            declared = (str(data.get("id") or "").strip().lower()
                        if isinstance(data, dict) else "")
            # The FILE NAME is what resolves, so it is the profile's identity:
            # overriding a disagreeing internal id here keeps the listing and
            # `set-venue` on one rule (a hand-added my-venue.json declaring id
            # "other" used to be advertised as "other", which then resolved to
            # nothing). `set-venue --profile` still refuses the mismatch when a
            # file is deliberately installed.
            try:
                profile = VenueProfile(
                    dict(data, id=key) if isinstance(data, dict) else data,
                    origin=origin, path=path)
            except VenueProfileError as e:
                found.setdefault(key, {"id": key, "label": key,
                                       "error": str(e), "origin": origin,
                                       "path": str(path)})
                continue
            descriptor = {"id": key, "label": profile.label,
                          "description": profile.description,
                          "origin": origin, "path": str(path),
                          "default_journal": profile.default_journal}
            if declared and declared != key:
                descriptor["note"] = (
                    f"the file declares id {declared!r}; the file name {path.name!r} is "
                    f"the id `set-venue` resolves -- rename the file to {declared}.json "
                    f"or fix its id")
            if declared:
                owner = declared_owner.get(declared)
                if owner is not None and owner[1].parent == path.parent and owner[0] != key:
                    # Two files in the SAME directory declaring one id: name the
                    # duplicate instead of hiding it. The file whose NAME is the
                    # declared id is the rightful owner; the other one is the
                    # duplicate. This must run even when THIS file's name is
                    # the declared id: the duplicate may have been read first,
                    # and the outer `declared != key` guard made the rightful
                    # owner's correcting branch unreachable (F042).
                    if key == declared:
                        prior = found.get(owner[0])
                        if prior is not None and not prior.get("error"):
                            prior["error"] = (
                                f"{path}: the profile id {declared!r} is also declared by "
                                f"{owner[1]}; rename one id or remove the duplicate")
                        declared_owner[declared] = (key, path)
                    else:
                        descriptor["error"] = (
                            f"{path}: the profile id {declared!r} is already provided by "
                            f"{found.get(owner[0], {}).get('path') or owner[1]}; rename one "
                            f"id or remove the duplicate")
            if declared and declared not in declared_owner:
                declared_owner[declared] = (key, path)
            found.setdefault(key, descriptor)
    for vid, data in BUILTIN_VENUE_PROFILES.items():
        # NOT setdefault(): its default argument is evaluated EAGERLY, so a
        # shipped profile whose id is already in `found` could still raise
        # KeyError from a missing display field -- on `set-venue --list`, the
        # command whose job is to show the profiles and name the one to repair.
        if vid in found:
            continue
        found[vid] = {"id": vid, "label": data.get("label") or vid,
                      "description": data.get("description") or "",
                      "origin": "built-in", "path": None,
                      "default_journal": data.get("default_journal") or ""}
    return found


def matching_venue_profiles(venue_id, journal="", root=None, extra_dirs=(),
                            include_builtin=True) -> list:
    """Existing venue profiles a `add-venue <venue_id>` request would duplicate.

    `add-venue` downloads and builds a NEW profile with an agent. Before paying
    for that, a request that merely spells an existing venue differently must be
    recognised: the comparison ignores case and every non-alphanumeric character
    and tolerates ONE edit (`VENUE_FUZZY_MAX_EDITS`). `FrontiersInGenetics`,
    `frontiers_in_genetics`, `Frontiers-in-Genetics` and (one edit away)
    `Frontier_In_Genetics` all name the `frontiers-in-genetics` profile.

    A candidate is matched on its id, its label, or any journal name/alias it
    claims, against both the requested id and `--journal`. Only VALID profiles
    are candidates: a broken file is not reusable, so `add-venue` must still be
    allowed to rewrite it.

    Returns [] or a list (best first) of
    ``{"id", "label", "path", "journals", "field", "value", "exact"}`` where
    `field` is the matched name's kind ("id"/"label"/"journal"), `value` the
    matched existing name and `exact` whether the folded keys are identical
    (otherwise one edit apart). Nothing is written or downloaded.
    """
    wanted = []
    for field, value in (("id", venue_id), ("journal", journal)):
        text = str(value or "").strip()
        key = venue_name_key(text)
        if text and key:
            wanted.append((field, text, key))
    if not wanted:
        return []
    seen_dirs, dirs = set(), []
    for d in list(extra_dirs or ()) + list(venue_profile_search_dirs(root)):
        try:
            d = Path(d)
            if not d.is_dir():
                continue
            resolved = str(d.resolve())
        except OSError:
            continue
        if resolved in seen_dirs:
            continue
        seen_dirs.add(resolved)
        dirs.append(d)
    candidates = {}
    blocked = set()
    for d in dirs:
        try:
            paths = sorted(d.glob(f"*{VENUE_PROFILE_SUFFIX}"))
        except OSError:
            continue
        for path in paths:
            cid = path.stem.lower()
            if cid in candidates or cid in blocked:
                continue
            if path.is_symlink() or not path.is_file():
                blocked.add(cid)
                continue
            data = read_json(path, revive=False, lenient=True)
            if data is None:
                blocked.add(cid)
                continue
            try:
                profile = VenueProfile(
                    dict(data, id=cid) if isinstance(data, dict) else data,
                    origin="existing profile", path=path)
            except VenueProfileError:
                blocked.add(cid)
                continue
            journals = list(profile.known_journals())
            if profile.default_journal and profile.default_journal not in journals:
                journals.append(profile.default_journal)
            candidates[cid] = {"id": cid, "label": profile.label,
                               "path": str(path), "journals": journals}
    # A stripped tree may carry no `venue_profiles/` at all; the built-in copies
    # are still profiles this pipeline can see, so `add-venue generic` must not
    # download a second one.
    for cid, data in (BUILTIN_VENUE_PROFILES.items() if include_builtin else ()):
        if cid in candidates or cid in blocked or not isinstance(data, dict):
            continue
        journals = [str(x) for x in (list(data.get("journals") or [])
                                     + list(data.get("journal_aliases") or []))
                    if str(x).strip()]
        if data.get("default_journal") and data["default_journal"] not in journals:
            journals.append(data["default_journal"])
        candidates[cid] = {"id": cid, "label": str(data.get("label") or cid),
                           "path": None, "journals": journals}
    out = []
    for c in candidates.values():
        best = None
        names = [("id", c["id"]), ("label", c["label"])]
        names += [("journal", j) for j in c["journals"]]
        for field, value in names:
            key = venue_name_key(value)
            if not key:
                continue
            for _wfield, _wtext, wkey in wanted:
                exact = key == wkey
                if not exact:
                    if (len(key) < VENUE_FUZZY_MIN_KEY
                            or len(wkey) < VENUE_FUZZY_MIN_KEY):
                        continue
                    if not venue_keys_within_one_edit(key, wkey):
                        continue
                rank = (0 if exact else 1,
                        0 if field == "id" else (1 if field == "journal" else 2),
                        -len(key))
                if best is None or rank < best[0]:
                    best = (rank, field, value, exact)
        if best is not None:
            _rank, field, value, exact = best
            out.append({**c, "field": field, "value": value, "exact": exact})
    out.sort(key=lambda r: (0 if r["exact"] else 1,
                            0 if r["field"] == "id" else (1 if r["field"] == "journal" else 2),
                            r["id"]))
    return out


def load_venue_profile(venue_id, root=None) -> VenueProfile:
    """Resolve one venue id to a profile, or raise VenueProfileError/Unknown."""
    vid = str(venue_id or "").strip().lower()
    if not vid:
        raise VenueProfileError("no venue id given", unknown=True)
    if not VENUE_ID_RE.match(vid):
        raise VenueProfileError(f"invalid venue id {venue_id!r}: letters, digits, '.', '_', "
                                f"'+', '-' only", unknown=True)
    for d in venue_profile_search_dirs(root):
        path = Path(d) / f"{vid}{VENUE_PROFILE_SUFFIX}"
        if not path.is_file():
            # The listing lowercases the stem, so a file saved as `Nature.json`
            # was listed under `nature` but could never resolve on a
            # case-sensitive filesystem. Accept the unique case-insensitive
            # spelling of the id.
            try:
                matches = [p for p in Path(d).glob(f"*{VENUE_PROFILE_SUFFIX}")
                           if p.stem.lower() == vid]
            except OSError:
                matches = []
            if len(matches) != 1:
                continue
            path = matches[0]
        # Bounded, no-follow read: a symlinked/FIFO/oversized profile must be
        # refused rather than followed or read whole (F32).
        data = read_json(path, revive=False)
        if data is None:
            raise VenueProfileError(
                f"{path}: not readable JSON (missing, a symlink/FIFO/device, over the "
                f"size budget, or malformed)")
        origin = "root-local profile" if root is not None and \
            Path(d) == Path(root) / VENUE_PROFILES_DIRNAME else "shipped profile"
        # Resolution is by FILE NAME. A hand-added file whose JSON declares a
        # different internal id must not resolve under that id (the old second
        # pass did, while `set-venue --profile` refused the same file), and the
        # id the root records must be the one later commands can resolve, so the
        # file name is the profile's identity.
        if isinstance(data, dict):
            data = dict(data, id=vid)
        return VenueProfile(data, origin=origin, path=path)
    if vid in BUILTIN_VENUE_PROFILES:
        return VenueProfile(BUILTIN_VENUE_PROFILES[vid], origin="built-in")
    raise VenueProfileError(f"unknown venue {venue_id!r}", unknown=True)


def unknown_venue_message(venue_id, root=None) -> str:
    """The one message an operator needs when a venue id resolves to nothing."""
    known = ", ".join(sorted(available_venue_profiles(root)))
    try:
        prog = Path(__file__).name
    except NameError:                   # pragma: no cover -- __file__ always set here
        prog = "paper_refine_pipeline.py"
    return (f"unknown venue {venue_id!r}: no venue profile named "
            f"{str(venue_id or '').strip().lower()!r} was found.\n"
            f"       Available venues: {known or '(none)'}\n"
            f"       List them with `{prog} set-venue --list`. For a FRESH root, create the "
            f"profile as a JSON file and run "
            f"`{prog} setup --source <dir> --root <dir> --venue-profile <file>` (no prior root "
            f"needed); on an EXISTING root use `set-venue <id> --profile <file>`, or place the "
            f"file in {VENUE_PROFILES_DIRNAME}/<id>{VENUE_PROFILE_SUFFIX} next to the script.")


def generic_venue_profile() -> VenueProfile:
    """The shipped no-cap profile: a safe fallback when a root's profile is broken.

    It sets no venue-specific numbers (only the pipeline's cover-letter
    preference), so a caller that cannot resolve the root's venue can measure
    nothing against another venue's caps (F50).
    """
    try:
        return VenueProfile(BUILTIN_VENUE_PROFILES["generic"], origin="built-in")
    except VenueProfileError:                                 # pragma: no cover -- shipped data
        return default_venue_profile()


def default_venue_profile() -> VenueProfile:
    """The profile a call that has no root at hand uses (the built-in default).

    This returns the GUARDED object, not a fresh
    `VenueProfile(BUILTIN_VENUE_PROFILES[...])`: that construction re-validated
    the raw shipped data and made one bad hand edit of
    `venue_profiles/<default>.json` brick every command at import (the
    module-level LENGTH_RULE/STANDING_EXEMPTIONS constants call this function),
    including the `set-venue` path that exists to repair it. The guard falls
    back to the embedded literal and warns.
    """
    return _DEFAULT_VENUE_OBJ


# =====================================================================
# VENUE EXEMPLARS -> ADVISORY STRUCTURE NORMS (word / latex templates)
# =====================================================================
# A venue MAY ship a shared, pinned exemplar corpus:
#
#   venue_profiles/<venue-id>.manuscripts/   recently published articles
#                                            downloaded from the venue's OWN
#                                            website / OA sources
#   venue_profiles/<venue-id>.templates/     the DERIVED, structure-only pack:
#                                            structure.json, the summary, the
#                                            word/latex skeletons and MANIFEST
#
# The manuscripts are read ONLY for their STRUCTURE (section order, abstract,
# statement placement); no prose is copied, the pack is generated by CODE (so
# it is deterministic and hash-pinned), and the derived norms are ADVISORY in
# the guided-review/rewrite prompts -- never a gate, never a substitute for the
# venue's own author guidelines (which the profile carries).
VENUE_EXEMPLAR_SUFFIX = ".manuscripts"
VENUE_TEMPLATE_SUFFIX = ".templates"
VENUE_NORM_FILE = "venue_architecture.md"
VENUE_STRUCTURE_FILE = "structure.json"
VENUE_PACK_MANIFEST = "MANIFEST.json"
VENUE_WORD_TEMPLATE = "word-template.md"
VENUE_LATEX_TEMPLATE = "latex-template.tex"
VENUE_EXEMPLAR_TEXT_SUFFIXES = (".tex", ".md", ".markdown", ".txt")
VENUE_EXEMPLAR_DOCX_SUFFIXES = (".docx",)
# The journal's OWN template files (Word .dotx/.docx, LaTeX .tex/.cls/.sty),
# unzipped into this sibling dir. They are AUTHORITATIVE: the derived skeleton,
# the mandatory sections and the class file all come from here when present.
VENUE_OFFICIAL_SUFFIX = ".official"
VENUE_OFFICIAL_REQUIREMENTS = "requirements.json"
TEX_DOCCLASS_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{([^{}]+)\}")

TEX_SECTION_RE = re.compile(r"\\(part|chapter|section|subsection|subsubsection)\*?\{([^{}]*)\}")
MD_HEADING_RE = re.compile(r"^(#{1,4})[ \t]+(.+?)[ \t]*$", re.M)
TEX_ABSTRACT_RE = re.compile(r"\\begin\{abstract\}", re.I)
MD_ABSTRACT_RE = re.compile(r"^#{1,3}[ \t]+abstract\b", re.I | re.M)
_TEX_LEVELS = {"part": 1, "chapter": 1, "section": 1, "subsection": 2, "subsubsection": 3}
# Statement placement is what a venue's structure prescribes beyond the body
# sections; the label is the canonical name the templates use.
VENUE_STATEMENT_PATTERNS = (
    ("Data availability", re.compile(r"data\s+availability", re.I)),
    ("Code availability", re.compile(r"code\s+availability", re.I)),
    ("Ethics", re.compile(r"\bethic", re.I)),
    ("Funding", re.compile(r"\bfunding\b", re.I)),
    ("Author contributions", re.compile(r"author\s+contributions?", re.I)),
    ("Competing interests", re.compile(r"competing\s+interests?|conflict\s+of\s+interest", re.I)),
    ("Acknowledgements", re.compile(r"acknowledg", re.I)),
    ("Supplementary material", re.compile(
        r"supplement(?:ary|al)\s+(material|information|data|tables?|figures?|methods?)", re.I)),
)
# Journal template FILES often embed the venue's own GUIDELINES as sections
# ("Article types", "Manuscript Formatting", ...) next to the sample manuscript.
# Those are not manuscript sections: they are filtered from both tiers (the
# operator can still pin extra mandatory sections in requirements.json).
VENUE_GUIDANCE_SECTIONS = {
    "article types", "manuscript formatting", "nomenclature", "additional requirements",
    "reference styles", "reference style", "figure captions", "keywords",
    "permission to reuse and copyright", "international phonetic alphabet",
    "resource identification initiative", "life science identifiers",
}


def _is_guidance_title(title) -> bool:
    """True when a heading belongs to the template's own instructions."""
    low = str(title or "").strip().strip(":").strip().lower()
    return not low or low in VENUE_GUIDANCE_SECTIONS


def _validated_artifact_venue_id(venue_id, what: str) -> str:
    """A validated venue id for a path join (`<id>.official` etc.), or raise.

    `load_venue_profile` rejects an id with a leading '.' or a path separator, but
    the pack/exemplar helpers interpolated the caller's RAW id into
    `Path(d) / f"{vid}<suffix>"` (F78), so `../x` could resolve -- and
    `build-venue-templates` could WRITE -- outside the profile store. The same
    check now guards every path-building use of the id.
    """
    vid = str(venue_id or "").strip().lower()
    if not vid or not VENUE_ID_RE.match(vid):
        raise VenueProfileError(
            f"invalid venue id {venue_id!r} for {what}: letters, digits, '.', '_', "
            f"'+', '-' only", unknown=True)
    return vid


def venue_exemplar_dirs(venue_id, root=None) -> list:
    """Existing `<venue-id>.manuscripts/` dirs, precedence order (root first)."""
    vid = _validated_artifact_venue_id(venue_id, "the exemplar corpus")
    out = []
    for d in venue_profile_search_dirs(root):
        p = Path(d) / f"{vid}{VENUE_EXEMPLAR_SUFFIX}"
        if p.is_dir() and not p.is_symlink():
            out.append(p)
    return out


def venue_pack_dir(venue_id, root=None):
    """The venue's generated template pack dir, or None when it does not exist."""
    vid = _validated_artifact_venue_id(venue_id, "the template pack")
    for d in venue_profile_search_dirs(root):
        p = Path(d) / f"{vid}{VENUE_TEMPLATE_SUFFIX}"
        if not p.is_symlink() and (p / VENUE_NORM_FILE).is_file():
            return p
    return None


def venue_official_dirs(venue_id, root=None, profiles_dir=None) -> list:
    """Existing `<venue-id>.official/` dirs (explicit profiles_dir first)."""
    vid = _validated_artifact_venue_id(venue_id, "the official template corpus")
    out = []
    if profiles_dir:
        p = Path(profiles_dir) / f"{vid}{VENUE_OFFICIAL_SUFFIX}"
        if p.is_dir() and not p.is_symlink():
            out.append(p)
    for d in venue_profile_search_dirs(root):
        p = Path(d) / f"{vid}{VENUE_OFFICIAL_SUFFIX}"
        if p.is_dir() and not p.is_symlink() and p not in out:
            out.append(p)
    return out


def _normalized_type_spellings(texts) -> list:
    """Article-type names normalized for DOCX-name matching (deduped, ordered)."""
    out = []
    for text in texts:
        norm = re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()
        if norm and norm not in out:
            out.append(norm)
    return out


def _normalized_article_type_names(profile) -> list:
    """The selected article type's own name spellings (normalized), or [].

    `letter-to-the-editor` normalizes to `letter to the editor`, `editorial`
    to itself: the spellings a run's own documents may legitimately carry.
    """
    if profile is None:
        return []
    label = ""
    for tid, tlabel, _carries in profile.article_types():
        if tid == profile.article_type_id:
            label = tlabel
            break
    return _normalized_type_spellings((profile.article_type_id, label))


def article_type_manuscript_names(ctx=None) -> list:
    """The run's selected article type as DOCX-name spellings ([] when unset)."""
    prof = venue_profile_of(ctx, required=False)
    if prof is not None:
        return _normalized_article_type_names(prof)
    # A root whose venue profile is unavailable still records its article type.
    return _normalized_type_spellings((str(_ctx_cfg(ctx).get("article_type") or ""),))


def _name_is_article_type_manuscript(name, type_names=()) -> bool:
    """True when a DOCX name IS one of the selected article type's spellings.

    `letter-to-the-editor.docx` / `Letter_to_the_Editor.docx` name the
    MANUSCRIPT of a `letter-to-the-editor` run; a trailing version token
    (`-v2`, ` 2`) is ignored. Deliberately a FULL-name match: `main_letter.docx`
    or `letter_to_the_editor_comments.docx` are not the article type's name.
    """
    if not type_names:
        return False
    stem = Path(str(name or "")).stem
    norm = re.sub(r"[^a-z0-9]+", " ", stem.lower()).strip()
    if not norm:
        return False
    for t in type_names:
        t = re.sub(r"[^a-z0-9]+", " ", str(t or "").lower()).strip()
        if not t:
            continue
        if norm == t:
            return True
        if norm.startswith(t + " "):
            rest = norm[len(t) + 1:]
            if re.fullmatch(r"(?:v|rev|version|revision|draft)? ?\d{1,3}", rest):
                return True
            # The pipeline's own revision token (0x + 12 hex), a
            # `.final`/`_final` spelling and a combined form are version
            # suffixes too; without this, a renamed article-type manuscript
            # fell through to the `letter` -> cover branch (F64). An old
            # seven-character hex ending is ordinary filename text and is no
            # longer accepted as a version suffix here.
            if re.fullmatch(r"(?:final|draft|revised|revision|accepted|camera ready)", rest):
                return True
            if re.fullmatch(r"0x[0-9a-f]{12}", rest.replace(" ", "")):
                return True
            if re.fullmatch(
                    r"(?:final|draft|revised|revision|accepted|camera ready) "
                    r"?0x[0-9a-f]{12}", rest):
                return True
    return False


def _document_role_tokens(name) -> set:
    """Lowercase word tokens of a filename stem, including camelCase splits."""
    stem = Path(str(name or "")).stem
    stem = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", stem)
    return set(re.findall(r"[a-z0-9]+", stem.lower()))


# An authored REPLY is not a cover letter. The formatter's
# `is_cover_letter_doc` and the M19 predicate both apply this exclusion; the
# role resolver did not, so `cover-letter-response.docx` was routed to the
# cover template by one code path and rejected by the others (F09).
NON_COVER_LETTER_NAME_RE = re.compile(
    r"response|repl(?:y|ies)|rebuttal|point[\s_-]?by[\s_-]?point|"
    r"decision[\s_-]?(?:letter|notice)|referee|reviewer", re.I)


def docx_document_role(name, manuscript_names=()) -> str:
    """The submission role a package DOCX name advertises: main/supp/cover.

    ONE rule for the whole pipeline: the template resolver (which template a
    DOCX may adopt), the package verifier and the code-side normalizer all read
    the role the same way. A cover letter is a LETTER, not a manuscript: the
    manuscript template must never be applied to one (see
    `template_for_package_file`). `manuscript_names` are the run's OWN
    article-type spellings (`article_type_manuscript_names`): a document named
    for the selected type is that type's MANUSCRIPT, so a `letter-to-the-editor`
    document is a letter ONLY in a run whose article type is not
    `letter-to-the-editor` (a cover letter keeps its `cover` spelling there).
    """
    tokens = _document_role_tokens(name)
    # `supplemental` (the common US spelling) and the concatenated
    # `supplementarymaterial` were missing from the exact-token set, so
    # `Supplemental_Material.docx`/`.tex` was classified as `main` and its words
    # were charged to the article caps (or it could be chosen as the main LaTeX
    # sample). The prefix test covers every `supplement*` compound; `support`
    # does not start with `supplement` and stays `main` (see the role tests).
    if "supp" in tokens or "suppl" in tokens \
            or ("supporting" in tokens and "information" in tokens) \
            or any(re.fullmatch(
                r"supp(?:l(?:ement(?:s|al|ary|arymaterial|almaterial)?)?)?\d*", t)
                for t in tokens) \
            or any(re.fullmatch(r"suppl?\d+[a-z][a-z0-9]*", t) for t in tokens):
        # The last form is the concatenated `Supp1`/`Suppl2` spelling: the
        # tokenizer keeps the digit, so the exact-token tests missed it and a
        # supplementary document was counted as the MAIN manuscript.
        return "supp"
    # `coverletter` is the conventional concatenated spelling; camel-case
    # `CoverLetter` already splits into `cover` + `letter`, but the lowercase
    # form must not fall through to `main`.
    _base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    _reply = bool(NON_COVER_LETTER_NAME_RE.search(_base))
    if not _reply and ("cover" in tokens or "coverletter" in tokens):
        return "cover"
    if _name_is_article_type_manuscript(Path(str(name)).stem, manuscript_names):
        return "main"
    if "letter" in tokens and not _reply:
        return "cover"
    if "scope" in tokens and "statement" in tokens:
        return "other"
    if {"reporting", "summary"} <= tokens:
        return "other"
    # A PDF whose name carries no manuscript evidence is artwork/derived
    # material (e.g. `swarmHeatmap_CopyNumber_gain_ROC_AUC_tumor_only.pdf`),
    # not a main manuscript; explicit manuscript names (`main.pdf`,
    # `submit-...pdf`, `manuscript.pdf`) stay main.
    if Path(_base).suffix.lower() == ".pdf":
        manuscript_tokens = {
            "main", "manuscript", "paper", "article", "ms", "text", "submit",
            "submission", "preprint", "thesis", "revised", "revision", "final",
            "accepted", "camera", "ready"}
        if not tokens & manuscript_tokens \
                and not re.search(r"(?i)-0x[0-9a-f]{12}(?![0-9a-z])", _base):
            return "other"
    return "main"


_DECLARED_ROLE_TEMPLATE = {
    "main_manuscript": "main",
    "cover_letter": "cover",
    "supplementary_information": "supp",
    "supplementary_file": "supp",
    "response_to_reviewers": "other",
    "figure": "other",
    "archive": "other",
    "evidence": "other",
    "other": "other",
}


def package_document_role(name, manuscript_names=()) -> str:
    """The submission role for template/cap decisions, honoring declarations.

    The run's declared `documents[].role` map outranks every name heuristic
    (p30): a declared main manuscript named `supplement.docx` must still get
    the MAIN template, and a declared supplementary `SI.tex` the SUPPLEMENTARY
    template/caps (F34/F35).
    """
    try:
        declared = declared_document_role(Path(str(name or "")).name)
    except NameError:
        declared = ()
    if declared:
        mapped = _DECLARED_ROLE_TEMPLATE.get(declared[0])
        if mapped:
            return mapped
    return docx_document_role(name, manuscript_names)


def _profile_for_template_names(venue_id, root=None, profiles_dir=None):
    """The venue profile used to derive template-role names, or None."""
    vid = _validated_artifact_venue_id(venue_id, "the template-role profile")
    if profiles_dir:
        p = Path(profiles_dir) / f"{vid}{VENUE_PROFILE_SUFFIX}"
        if p.is_file():
            # Bounded, no-follow JSON read: a symlinked/FIFO/oversized profile
            # in profiles_dir must be refused, not followed/read whole (F16).
            data = read_json(p, revive=False)
            if not isinstance(data, dict):
                return None
            try:
                return VenueProfile(data, origin=str(p), path=p)
            except (OSError, ValueError, VenueProfileError):
                return None
    try:
        return load_venue_profile(vid, root=root)
    except VenueProfileError:
        return None


def official_template_files(venue_id, root=None, profiles_dir=None,
                            manuscript_names=None) -> dict:
    """The venue's OWN deliverable templates, resolved per format.

    Returns `{"official_dir", "word": {"main", "supplementary", "cover"},
    "latex": {"sample", "cover", "cls": [...], "bst": [...]}, "sha256": {path: digest}}`;
    an empty dict when the venue ships no `.official` corpus. The ROOT's copy
    wins (setup copies the whole venue_profiles/ tree into the root), so a
    root-local update is what runs.

    Roles are resolved from the file names the journals use (a Word template
    with "template" in its name, a supplementary sibling, and -- when a journal
    publishes one -- a cover-letter template such as `Cover_Letter.docx`; a
    LaTeX sample `.tex` plus the `.cls`/`.bst` it needs). `manuscript_names` is
    the run's OWN selected article-type spellings: a template named for that
    type is a MANUSCRIPT template, not a cover letter, exactly as the package
    verifier reads it. Nothing outside `.official` is consulted, and the files
    are never modified.
    """
    vid = str(venue_id or "").strip().lower()
    if manuscript_names is None:
        _prof = _profile_for_template_names(vid, root, profiles_dir)
        manuscript_names = _normalized_article_type_names(_prof)
    dirs = venue_official_dirs(vid, root, profiles_dir)
    if not dirs:
        return {}
    d = Path(dirs[0])
    if d.is_symlink():
        return {}
    word, latex = {}, {}
    for p in sorted(d.rglob("*")):
        # A symlink is not an official template: `is_file()` follows it while
        # `sha256_file` refuses it (O_NOFOLLOW), so one planted link raised
        # ELOOP out of the whole scan.
        if p.is_symlink() or not p.is_file():
            continue
        low = p.name.lower()
        if p.suffix.lower() in (".docx", ".dotx"):
            role = docx_document_role(p.name, manuscript_names)
            if role == "cover":
                word.setdefault("cover", p)
            elif role == "supp":
                word.setdefault("supplementary", p)
            else:
                word.setdefault("main", p)
        elif p.suffix.lower() in (".tex", ".ltx"):
            # The .tex branch must read the SAME role as the .docx branch: a
            # Cover_Letter.tex used to become the manuscript's LaTeX sample
            # (sorted() put it first) and its letter boilerplate entered the
            # venue's authoritative statements table.
            role = docx_document_role(p.name, manuscript_names)
            if role == "supp":
                latex.setdefault("supplementary", p)
            elif role == "cover":
                latex.setdefault("cover", p)
            elif "sample" not in latex:
                latex["sample"] = p
        elif p.suffix.lower() == ".cls":
            latex.setdefault("cls", []).append(p)
        elif p.suffix.lower() == ".sty":
            # A custom class/style package the venue's sample needs; it was
            # never staged, so the LaTeX package could not be built (F047).
            latex.setdefault("sty", []).append(p)
        elif p.suffix.lower() == ".bst":
            latex.setdefault("bst", []).append(p)
    # Prefer a file that literally calls itself the template for the main role.
    if not word.get("main") or "template" not in Path(word["main"]).name.lower():
        cands = [p for p in sorted(d.rglob("*"))
                 if p.is_file() and not p.is_symlink()
                 and p.suffix.lower() in (".docx", ".dotx")
                 and "template" in p.name.lower()
                 and docx_document_role(p.name, manuscript_names) == "main"]
        if cands:
            word["main"] = cands[0]
    files = {}
    for role, p in list(word.items()) + list(latex.items()):
        for q in (p if isinstance(p, list) else [p]):
            if isinstance(q, Path) and q.is_file() and not q.is_symlink():
                try:
                    files[str(q)] = sha256_file(q)
                except OSError:
                    continue
    return {"official_dir": d, "word": word, "latex": latex, "sha256": files}



_OFFICIAL_ARCHIVE_MAX_BYTES = 64 * 1024 * 1024
_OFFICIAL_MEMBER_MAX_BYTES = 32 * 1024 * 1024
_OFFICIAL_TOTAL_MAX_BYTES = 128 * 1024 * 1024
_OFFICIAL_MAX_MEMBERS = 256
_OFFICIAL_ALLOWED_SUFFIXES = (".docx", ".dotx", ".tex", ".ltx", ".cls", ".sty",
                              ".bst", ".bib", ".json")


def official_template_urls(profile) -> dict:
    """{format: URL} from a profile's reserved `sources` keys.

    `sources.word_templates` and `sources.latex_templates` are the existing
    Frontiers fields.  A profile with no such field declares no downloadable
    official template; nothing is guessed.
    """
    data = getattr(profile, "data", profile)
    if not isinstance(data, dict):
        return {}
    sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    out = {}
    for key, label in (("word_templates", "word"), ("latex_templates", "latex")):
        value = sources.get(key)
        if isinstance(value, str) and value.strip():
            out[label] = value.strip()
        elif isinstance(value, (list, tuple)):
            urls = [str(v).strip() for v in value if str(v or "").strip()]
            if urls:
                out[label] = urls[0]
    return out


def _official_archive_name(url: str, fallback: str) -> str:
    import urllib.parse
    name = Path(urllib.parse.urlparse(url).path).name or fallback
    return name if name.lower().endswith(".zip") else fallback


class _OfficialNoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse 3xx redirects so the documented HTTPS-only policy cannot be bypassed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _official_opener():
    return urllib.request.build_opener(_OfficialNoRedirectHandler)


def _official_download(url: str, timeout: int, cache_dir: Path = None,
                      refresh: bool = False, allow_network: bool = True) -> bytes:
    """Download one archive with size limits and a user-level cache."""
    import hashlib
    import urllib.parse
    parsed = urllib.parse.urlparse(str(url))
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"official template URL must be HTTPS: {url!r}")
    cache_path = None
    if cache_dir is not None:
        key = hashlib.sha256(str(url).encode("utf-8")).hexdigest()[:24]
        cache_path = Path(cache_dir) / f"{key}.zip"
        if not refresh and cache_path.is_file() and not cache_path.is_symlink():
            try:
                data = read_regular_file(cache_path,
                                         max_bytes=_OFFICIAL_ARCHIVE_MAX_BYTES + 1)
                if len(data) > _OFFICIAL_ARCHIVE_MAX_BYTES:
                    raise ValueError("cached official template archive is too large")
                if zipfile.is_zipfile(io.BytesIO(data)):
                    return data
            except (OSError, RuntimeError, ValueError, zipfile.BadZipFile):
                pass
    if not allow_network:
        raise ValueError(f"not in the template archive cache and network is disabled: {url}")
    rq = urllib.request.Request(
        str(url), headers={"User-Agent": "paper-pipeline/3.5 (venue templates)"})
    with _official_opener().open(rq, timeout=timeout) as r:
        length = str(r.headers.get("Content-Length") or "").strip()
        if length.isascii() and length.isdecimal():
            too_large = len(length) > 18
            if not too_large:
                too_large = int(length) > _OFFICIAL_ARCHIVE_MAX_BYTES
            if too_large:
                shown = length if len(length) > 18 else str(int(length))
                raise ValueError(
                    f"official template archive is too large ({shown} bytes): {url}")
        chunks, total = [], 0
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > _OFFICIAL_ARCHIVE_MAX_BYTES:
                raise ValueError(
                    f"official template archive exceeds {_OFFICIAL_ARCHIVE_MAX_BYTES} bytes: "
                    f"{url}")
            chunks.append(chunk)
    data = b"".join(chunks)
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ValueError(f"official template URL did not return a ZIP archive: {url}")
    if cache_path is not None:
        try:
            safe_mkdir(cache_path.parent)
            if cache_path.is_symlink():
                cache_path.unlink()
            write_bytes_atomic(cache_path, data)
        except (OSError, RuntimeError, ValueError):
            pass
    return data


def _official_extract_archive(data: bytes, dest: Path) -> list:
    """Extract allowed official-template members into `dest`, safely."""
    import stat
    from pathlib import PurePosixPath
    files = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if len(infos) > _OFFICIAL_MAX_MEMBERS:
            raise ValueError(
                f"official template archive has {len(infos)} members (limit "
                f"{_OFFICIAL_MAX_MEMBERS})")
        total = 0
        for info in infos:
            if info.is_dir():
                continue
            name = str(info.filename or "").replace("\\", "/")
            if name.startswith("/") or ".." in PurePosixPath(name).parts:
                raise ValueError(f"unsafe archive member path: {name!r}")
            if info.flag_bits & 0x1:
                raise ValueError(f"encrypted archive member: {name!r}")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError(f"unsupported archive compression for {name!r}")
            mode = (int(getattr(info, "external_attr", 0)) >> 16)
            if mode and stat.S_ISLNK(mode):
                raise ValueError(f"archive member is a symlink: {name!r}")
            suffix = PurePosixPath(name).suffix.lower()
            if suffix not in _OFFICIAL_ALLOWED_SUFFIXES:
                continue
            if int(info.file_size) > _OFFICIAL_MEMBER_MAX_BYTES:
                raise ValueError(
                    f"archive member {name!r} declares too many bytes "
                    f"({info.file_size})")
            with zf.open(info) as fh:
                member = fh.read(_OFFICIAL_MEMBER_MAX_BYTES + 1)
            if len(member) > _OFFICIAL_MEMBER_MAX_BYTES:
                raise ValueError(f"archive member {name!r} exceeds the size limit")
            total += len(member)
            if total > _OFFICIAL_TOTAL_MAX_BYTES:
                raise ValueError("official template archive exceeds the total size limit")
            rel = PurePosixPath(name)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"unsafe archive member path: {name!r}")
            target = Path(dest) / str(rel)
            safe_mkdir(target.parent)
            write_bytes_atomic(target, member)
            files.append(str(rel))
    return files


def _official_has_readable(dest: Path) -> bool:
    for p in sorted(Path(dest).rglob("*")):
        if p.is_file() and not p.is_symlink() \
                and p.suffix.lower() in (".docx", ".dotx", ".tex", ".ltx", ".cls",
                                         ".sty"):
            return True
    return False


def _official_label_complete(dest: Path, label: str, url: str) -> bool:
    """Whether one declared format has both its archive and readable members.

    The archive itself is part of the contract: `fetch-venue-templates` keeps
    the downloaded ZIP beside the extracted files, and the operator's missing
    `Frontiers_Word_Templates.zip` / `Frontiers_LaTeX_Templates.zip` are exactly
    the files a presence check must notice.  A format that has extracted files
    but lost its archive is therefore still incomplete.  Symlinks are not
    templates (the rest of the official-template reader ignores them too).
    """
    arch_dir = Path(dest) / label
    if arch_dir.is_symlink() or not arch_dir.is_dir():
        return False
    archive = arch_dir / _official_archive_name(url, f"{label}-templates.zip")
    if archive.is_symlink() or not archive.is_file():
        return False
    return _official_has_readable(arch_dir)


def official_template_missing(venue_id: str, profiles_dir, profile) -> list:
    """The declared formats whose archive/members are absent from `.official`."""
    vid = _validated_artifact_venue_id(venue_id, "the official template check")
    urls = official_template_urls(profile)
    if not urls:
        return []
    final = Path(profiles_dir) / f"{vid}{VENUE_OFFICIAL_SUFFIX}"
    if final.is_symlink() or not final.is_dir():
        return sorted(urls)
    return sorted(label for label, url in urls.items()
                  if not _official_label_complete(final, label, url))


def _official_manifest_entries(dest: Path) -> list:
    p = Path(dest) / "manifest.json"
    if p.is_symlink() or not p.is_file():
        return []
    try:
        data = read_json(p, revive=False)
    except Exception:                                             # noqa: BLE001
        return []
    if not isinstance(data, list):
        return []
    return [entry for entry in data
            if isinstance(entry, dict) and entry.get("format")]


def _copy_official_regular_tree(src: Path, dst: Path) -> None:
    """Copy regular files only; a link is never a template or a pinned file."""
    for entry in sorted(Path(src).iterdir()):
        if entry.is_symlink():
            continue
        target = Path(dst) / entry.name
        if entry.is_dir():
            safe_mkdir(target)
            _copy_official_regular_tree(entry, target)
        elif entry.is_file():
            safe_mkdir(target.parent)
            shutil.copy2(entry, target)


def _seed_official_from_existing(src: Path, dst: Path, skip_labels=()) -> None:
    """Carry operator pins (requirements.json) and untouched formats forward.

    Fetching one missing format must not discard the other format, a pinned
    `requirements.json`, or a hand-added official file.  The labels being
    re-fetched are removed from the staged copy; everything else travels.
    """
    skipped = set(skip_labels)
    for entry in sorted(Path(src).iterdir()):
        if entry.is_symlink() or entry.name == "manifest.json":
            continue
        if entry.is_dir() and entry.name in skipped:
            continue
        target = Path(dst) / entry.name
        if entry.is_dir():
            safe_mkdir(target)
            _copy_official_regular_tree(entry, target)
        elif entry.is_file():
            safe_mkdir(target.parent)
            shutil.copy2(entry, target)


def fetch_official_templates(venue_id: str, profiles_dir, profile,
                             refresh: bool = False, timeout: int = 40,
                             cache_dir=None, download=True) -> dict:
    """Fetch and publish the official template archives for one venue profile.

    The profile's `sources.word_templates` / `sources.latex_templates` URLs are
    the authoritative inputs (the Frontiers profile already carries them).
    Only the missing declared format(s) are fetched; an existing format, pinned
    `requirements.json` and other official files travel into the validated
    staging tree.  A failed fetch leaves an existing good `.official` intact.
    The function then derives the structure-only `.templates` pack.  It never
    rewrites the profile.
    """
    import tempfile
    from datetime import datetime, timezone
    vid = _validated_artifact_venue_id(venue_id, "the official template fetch")
    store = Path(profiles_dir)
    urls = official_template_urls(profile)
    if not urls:
        return {"venue": vid, "status": "no_urls", "errors": [], "official_files": 0}
    final = store / f"{vid}{VENUE_OFFICIAL_SUFFIX}"
    if final.is_symlink():
        raise ValueError(f"refusing symlinked official-template directory {final}")
    missing = (sorted(urls) if refresh
               else [label for label, url in sorted(urls.items())
                     if not _official_label_complete(final, label, url)])
    if not missing:
        # Existing official files still need the derived pack when the caller
        # explicitly asks to fetch/build (`fetch-venue-templates` promises the
        # pack, not only the download).
        pack, errors = None, []
        try:
            pack = (build_venue_templates(vid, profiles_dir=store) or {}).get("pack")
        except Exception as e:                                    # noqa: BLE001
            errors.append(f"pack build: {type(e).__name__}: {e}")
        return {"venue": vid, "status": "existing",
                "official_dir": str(final),
                "official_files": sum(1 for p in final.rglob("*") if p.is_file()),
                "pack": str(pack) if pack else None,
                "errors": errors}
    source = (getattr(profile, "data", profile) or {})
    sources = source.get("sources") if isinstance(source.get("sources"), dict) else {}
    license_note = str(sources.get("template_license") or sources.get("license_note")
                       or "not stated in profile; verify at source_url").strip()
    cache = Path(cache_dir) if cache_dir else None
    safe_mkdir(store)
    staging = Path(tempfile.mkdtemp(prefix=f".{vid}{VENUE_OFFICIAL_SUFFIX}-", dir=str(store)))
    off = staging / f"{vid}{VENUE_OFFICIAL_SUFFIX}"
    entries, errors = [], []
    try:
        safe_mkdir(off)
        if final.is_dir():
            _seed_official_from_existing(final, off, skip_labels=missing)
            entries = [entry for entry in _official_manifest_entries(final)
                       if entry.get("format") not in set(missing)]
        for label in missing:
            url = urls[label]
            try:
                data = _official_download(url, timeout, cache, refresh,
                                          allow_network=download)
                # Keep the archive and extract its readable members.
                archive_name = _official_archive_name(url, f"{label}-templates.zip")
                arch_dir = off / label
                safe_mkdir(arch_dir)
                write_bytes_atomic(arch_dir / archive_name, data)
                files = _official_extract_archive(data, arch_dir)
                if not files:
                    raise ValueError(
                        f"archive {archive_name!r} contained no readable template file")
                entries.append({
                    "source_url": url,
                    "format": label,
                    "archive": f"{label}/{archive_name}",
                    "archive_sha256": sha256_file(arch_dir / archive_name),
                    "files": [f"{label}/{f}" for f in files],
                    "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "license_note": license_note,
                })
            except Exception as e:                                    # noqa: BLE001
                errors.append(f"{label}: {type(e).__name__}: {e}")
        # A failed fetch must not destroy a good existing copy.  On a first
        # fetch, publish the successful format(s) and report the failed one.
        if errors and final.is_dir() and _official_has_readable(final):
            rmtree_force(staging, ignore_errors=True)
            return {"venue": vid, "status": "partial-failed", "errors": errors,
                    "official_dir": str(final)}
        if not entries:
            rmtree_force(staging, ignore_errors=True)
            return {"venue": vid, "status": "failed", "errors": errors,
                    "official_dir": str(final)}
        write_json_atomic(off / "manifest.json",
                          sorted(entries, key=lambda e: str(e.get("format"))))
        if not _official_has_readable(off):
            raise ValueError("no readable official template file after extraction")
        # Replace only after the complete staged tree validates; keep the old
        # tree as a backup and restore it if the swap fails (F22).
        backup = None
        if final.exists():
            backup = final.with_name(
                f"{final.name}.previous-{os.getpid()}-{time.time_ns()}")
            os.replace(str(final), str(backup))
        try:
            os.replace(str(off), str(final))
        except BaseException:
            if backup is not None and not final.exists():
                os.replace(str(backup), str(final))
            rmtree_force(staging, ignore_errors=True)
            raise
        if backup is not None:
            rmtree_force(backup, ignore_errors=True)
        rmtree_force(staging, ignore_errors=True)
        pack = None
        try:
            report = build_venue_templates(vid, profiles_dir=store)
            pack = report.get("pack")
        except Exception as e:                                        # noqa: BLE001
            errors.append(f"pack build: {type(e).__name__}: {e}")
        return {"venue": vid,
                "status": "fetched" if not errors else "partial",
                "official_dir": str(final),
                "official_files": sum(1 for p in final.rglob("*") if p.is_file()),
                "word": [str(p) for p in sorted(final.rglob("*.docx"))],
                "latex": [str(p) for p in sorted(final.rglob("*.tex"))],
                "pack": str(pack) if pack else None,
                "errors": errors}
    except Exception:
        rmtree_force(staging, ignore_errors=True)
        raise


def stage_venue_template(ctx: "Ctx", sb: Path) -> dict:
    """Stage the venue's official templates into one sandbox, read-only.

    A prompt that says "use the venue's own template" is not actionable when the
    template lives outside the sandbox: agents are confined to their sandbox
    (plus the skills). Every producing/reviewing sandbox therefore gets a
    `venue_template/` copy (sha256-pinned in its own manifest) when the venue
    ships one. Returns the staged manifest (empty when there is nothing to
    stage), and is idempotent.
    """
    res = official_template_files(venue_id_of(ctx), ctx.root,
                                  manuscript_names=article_type_manuscript_names(ctx))
    if not res or not venue_templates_enabled():
        return {}
    # The sandbox is agent-writable: a previous attempt can leave
    # `venue_template` (or a role directory) as a symlink to an outside
    # directory, so create every level through the no-follow guard and write
    # each template atomically instead of `copy2`-ing through a planted link.
    dst = safe_mkdir(sb / "venue_template")
    staged = {}
    for role, value in (("word", res.get("word") or {}), ("latex", res.get("latex") or {})):
        for key, p in value.items():
            for q in (p if isinstance(p, list) else [p]):
                if not isinstance(q, Path) or q.is_symlink() or not q.is_file():
                    continue
                target = dst / role / q.name
                same = False
                if target.is_symlink():
                    # A previous attempt can leave the staged copy as a link
                    # into/outside the sandbox. `is_file()` follows it and the
                    # no-follow hash raised ELOOP; replace the link instead.
                    target.unlink()
                elif target.is_file():
                    try:
                        same = sha256_file(target) == sha256_file(q)
                    except OSError:
                        same = False
                if not same:
                    safe_mkdir(target.parent)
                    if target.is_symlink():
                        target.unlink()
                    elif target.is_file():
                        # the previously staged copy is 0444: an UPDATED venue
                        # template must still be re-stageable
                        make_writable(target)
                    write_bytes_atomic(target, read_regular_file(q))
                with contextlib.suppress(OSError):
                    os.chmod(target, 0o444)
                staged[f"{role}/{q.name}"] = sha256_file(target)
    if staged:
        write_json_atomic(dst / "manifest.json",
                          {"venue": venue_id_of(ctx), "files": staged})
    return staged


def venue_templates_enabled() -> bool:
    """Is the official-template pass on? Default YES; `PAPER_VENUE_TEMPLATES=0` opts out.

    The restyle is default-on because the operator asked for template
    conformance; the escape hatch exists for a venue whose template is wrong or
    for a run that must keep the author's own formatting byte-for-byte.
    """
    v = os.environ.get("PAPER_VENUE_TEMPLATES", "").strip().lower()
    return v not in ("0", "false", "no", "off")


def extract_official_template(path: Path) -> dict:
    """Structure of ONE journal-provided template file (never prose)."""
    suffix = path.suffix.lower()
    if suffix in VENUE_EXEMPLAR_TEXT_SUFFIXES:
        # Read under the byte budget FIRST: an over-budget/symlinked template
        # must not even be hashed whole (F17).
        text = read_text_bounded(path, errors="replace")
        if text is None:
            return {"skipped": "unreadable"}
        try:
            _sha = sha256_file(path)
        except OSError:
            return {"skipped": "unreadable"}
        out = {"file": path.name, "format": suffix.lstrip("."), "sha256": _sha,
               "documentclass": "", "sections": [], "abstract": False, "statements": []}
        # A commented-out declaration or a fenced example is not authoritative
        # structure: run every discovery on the SAME comment/fence-stripped
        # text the section reader uses.
        text = _strip_source_markup(text, suffix)
        m = TEX_DOCCLASS_RE.search(text)
        out["documentclass"] = m.group(1).strip() if m else ""
        out["sections"] = [{"level": lvl, "title": title}
                           for lvl, title in _sections_from_text(text, suffix)]
        out["abstract"] = bool(TEX_ABSTRACT_RE.search(text) if suffix == ".tex"
                               else MD_ABSTRACT_RE.search(text))
        out["statements"] = [label for label, pat in VENUE_STATEMENT_PATTERNS if pat.search(text)]
        return out
    try:
        _sha = sha256_file(path)
    except OSError:
        return {"skipped": "unreadable"}
    out = {"file": path.name, "format": suffix.lstrip("."), "sha256": _sha,
           "documentclass": "", "sections": [], "abstract": False, "statements": []}
    if suffix in (".cls", ".sty", ".bst"):
        # A class/style file carries no skeleton; its hash pins it and the
        # documentclass is taken from the sample .tex beside it.
        return out
    # A .dotx is the same OOXML package as .docx: the official-support
    # discovery admits it, so the extractor must parse it too -- otherwise a
    # .dotx-only official directory produced a `skipped` record instead of the
    # venue's Word skeleton (F047).
    if suffix in VENUE_EXEMPLAR_DOCX_SUFFIXES or suffix == ".dotx":
        parsed = _docx_exemplar_text(path)
        if parsed is None:
            return {"skipped": "docx text could not be extracted (paper_docx_format.py missing "
                               "or not a readable .docx/.dotx)"}
        sections, text = parsed
        out["sections"] = [{"level": lvl, "title": title} for lvl, title in sections]
        out["abstract"] = any(lvl == 1 and t.strip().lower() == "abstract" for lvl, t in sections)
        out["statements"] = [label for label, pat in VENUE_STATEMENT_PATTERNS if pat.search(text)]
        return out
    return {"skipped": f"unsupported suffix {suffix!r}"}


def official_skeleton(records: list, explicit_requirements: dict = None) -> dict:
    """The AUTHORITATIVE skeleton: mandatory sections, class file, statements.

    `mandatory_sections` are the sections present in EVERY parsed official
    sample document, plus any the operator lists explicitly in
    `<venue-id>.official/requirements.json` (`{"mandatory_sections": [...]}`).
    """
    # F114: every derived field (sections, class, statements) comes from the
    # MAIN samples only. A supplementary template's headings/class must not
    # become the venue's authoritative skeleton.
    main_records = [r for r in records
                    if str(r.get("role") or "main") == "main"]
    n = len(main_records)
    positions, spellings, counts = {}, {}, {}
    st_positions, st_spellings = {}, {}
    for rec in main_records:
        # A section is present in a SAMPLE at most once: counting every heading
        # occurrence made a template that repeats "Results" look like two
        # samples carrying it, and `present` then satisfied the every-sample
        # mandatory test (F40).
        seen_in_record = set()
        for i, sec in enumerate(rec.get("sections") or []):
            if int(sec.get("level") or 0) != 1:
                continue
            key = str(sec.get("title") or "").strip().lower()
            if not key or _is_guidance_title(sec.get("title")):
                continue
            if _section_is_statement(sec.get("title")):
                # Statement sections are carried by `statements`, not by the
                # body order / mandatory-section list; their SPELLING (the
                # template's own wording) is kept for the skeleton.
                st_positions.setdefault(key, []).append(i)
                st_spellings.setdefault(key, {})
                st_spellings[key][sec["title"].strip()] = \
                    st_spellings[key].get(sec["title"].strip(), 0) + 1
                continue
            if key in seen_in_record:
                continue
            seen_in_record.add(key)
            counts[key] = counts.get(key, 0) + 1
            positions.setdefault(key, []).append(i)
            spellings.setdefault(key, {})
            spellings[key][sec["title"].strip()] = spellings[key].get(sec["title"].strip(), 0) + 1
    order = sorted(counts, key=lambda k: (sum(positions[k]) / len(positions[k]), k))
    sections = [{"title": max(spellings[k], key=spellings[k].get), "present": counts[k],
                 "n_samples": n,
                 "mean_position": round(sum(positions[k]) / len(positions[k]), 2)}
                for k in order]
    mandatory = [s["title"] for s in sections if n and s["present"] == n]
    classes = [r.get("documentclass") for r in main_records if r.get("documentclass")]
    statements = []
    for label, _pat in VENUE_STATEMENT_PATTERNS:
        c = sum(1 for r in main_records if label in (r.get("statements") or []))
        if c:
            statements.append({"label": label, "present": c, "n_samples": n})
    st_order = sorted(st_positions, key=lambda k: (sum(st_positions[k]) / len(st_positions[k]), k))
    statement_sections, seen_st = [], set()
    for k in st_order:
        title = max(st_spellings[k], key=st_spellings[k].get)
        word_key = tuple(sorted(set(re.findall(r"[a-z0-9]+", title.lower()))))
        if word_key in seen_st:
            continue
        seen_st.add(word_key)
        statement_sections.append(title)
    # Mandatory sections are computed over the MAIN samples that carry a BODY at
    # all: a supplementary-material template in the same pack must not veto a body
    # section the main samples all share (F67). A sample's role comes from its
    # file name (`docx_document_role`); a record built by a caller that carries no
    # role is a main sample (the pre-F67 shape).
    main_counts, body_samples = {}, 0
    for rec in main_records:
        body_keys = set()
        for sec in (rec.get("sections") or []):
            if int(sec.get("level") or 0) != 1:
                continue
            title = sec.get("title")
            if _is_guidance_title(title) or _section_is_statement(title):
                continue
            body_keys.add(str(title or "").strip().lower())
        if not body_keys:
            continue
        body_samples += 1
        for key in body_keys:
            main_counts[key] = main_counts.get(key, 0) + 1
    mandatory = [s["title"] for s in sections
                 if body_samples
                 and main_counts.get(s["title"].strip().lower(), 0) >= body_samples]
    # The operator's pinned sections must survive the body-samples recompute:
    # requirements.json is authoritative about what this venue ALWAYS requires,
    # even when the sampled official templates do not all carry the section.
    for extra in ((explicit_requirements or {}).get("mandatory_sections") or []):
        if str(extra).strip() and str(extra).strip().lower() not in \
                {m.lower() for m in mandatory}:
            mandatory.append(str(extra).strip())
    return {"n_samples": n, "documentclass": classes[0] if classes else "",
            "sections": sections, "mandatory_sections": mandatory,
            "statements": statements,
            "statement_sections": statement_sections,
            "files": [{"file": r["file"], "format": r.get("format"), "sha256": r["sha256"]}
                      for r in records]}


def _validated_official_requirements(official: dict, struct_path) -> dict:
    """Shape-check the pack's `official` block before it becomes requirements (F70).

    `official_template_requirements` only required an object. A string
    `mandatory_sections` was then iterated one CHARACTER at a time into bogus
    requirements, and a string `statements` entry crashed the whole conformance
    scan (which p04 records only as an opaque `official_template: {error}`,
    dropping the class). A broken/hand-edited pack is reported, naming the field.
    """
    def bad(field, want, got):
        raise VenueProfileError(
            f"{struct_path}: the venue template pack's official {field!r} must be {want} "
            f"(got {got}); regenerate it with `build-venue-templates`")

    sections = official.get("sections")
    if sections is not None:
        if not isinstance(sections, list):
            bad("sections", "a list of objects with a string title", type(sections).__name__)
        for sec in sections:
            if not isinstance(sec, dict) or not isinstance(sec.get("title"), str):
                bad("sections", "a list of objects with a string title", repr(sec))
    pinned = official.get("mandatory_sections")
    if pinned is not None:
        if isinstance(pinned, str) or not isinstance(pinned, list):
            bad("mandatory_sections", "a list of non-empty strings",
                type(pinned).__name__)
        for item in pinned:
            if not isinstance(item, str) or not item.strip():
                bad("mandatory_sections", "a list of non-empty strings", repr(item))
    statements = official.get("statements")
    if statements is not None:
        if not isinstance(statements, list):
            bad("statements", "a list of objects with a string label",
                type(statements).__name__)
        for stmt in statements:
            if not isinstance(stmt, dict) or not isinstance(stmt.get("label"), str):
                bad("statements", "a list of objects with a string label", repr(stmt))
    documentclass = official.get("documentclass")
    if documentclass is not None and not isinstance(documentclass, str):
        # A list/int here survived validation and scan_template_conformance
        # stringified it, making the class row impossible to satisfy (F256).
        bad("documentclass", "a string class name ('' when the template declares none)",
            repr(documentclass))
    return official


def _validated_explicit_requirements(data, where: str) -> dict:
    """The operator's pinned requirements, SHAPE-checked before use (F69).

    A syntactically valid `requirements.json` of the wrong shape used to crash the
    build (a list has no `.get`) or, worse, install one mandatory section per
    CHARACTER of a string. Fail the build instead, naming the file and the field
    (the same way an unreadable pin is failed by F197).
    """
    if data is None:
        return {}
    if not isinstance(data, dict):
        die(f"{where}: the operator's pinned official requirements must be a JSON object "
            f"such as {{\"mandatory_sections\": [\"Data availability\"]}}, not "
            f"{type(data).__name__}; fix or remove that file")
    out = dict(data)
    pinned = out.get("mandatory_sections")
    if pinned is not None:
        if isinstance(pinned, str) or not isinstance(pinned, list):
            die(f"{where}: 'mandatory_sections' must be a JSON LIST of section titles "
                f"(got a {type(pinned).__name__}); a bare string would be read one "
                f"character at a time. Fix or remove that file")
        cleaned = []
        for item in pinned:
            if not isinstance(item, str) or not item.strip():
                die(f"{where}: every 'mandatory_sections' entry must be a non-empty string "
                    f"(got {item!r}); fix or remove that file")
            cleaned.append(item.strip())
        out["mandatory_sections"] = cleaned
    return out


def official_template_requirements(venue_id, root=None) -> dict:
    """The pinned official-template requirements a session must conform to.

    `advisory_sections` carries the recent-practice order from the same pack:
    some official template packs yield only one parsible official section
    (Frontiers' does), so the architecture-order scan falls back to the
    advisory order -- always labelled as advisory in the row it emits.
    """
    pack = venue_pack_dir(venue_id, root)
    if pack is None:
        return {}
    struct_path = pack / VENUE_STRUCTURE_FILE
    if struct_path.is_symlink():
        raise VenueProfileError(
            f"{struct_path}: the venue template pack's {VENUE_STRUCTURE_FILE} must be a "
            f"regular file, not a symlink; regenerate it with `build-venue-templates` "
            f"or remove the pack")
    try:
        data = json.loads(read_regular_file(struct_path,
                                            max_bytes=MAX_JSON_BYTES).decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        # The pack EXISTS (venue_pack_dir found its summary), so an unreadable
        # structure.json is a BROKEN pack, not a venue that ships none: returning
        # {} here let the caller skip every official-template requirement (F198).
        raise VenueProfileError(
            f"{struct_path}: the venue template pack's {VENUE_STRUCTURE_FILE} cannot be "
            f"read ({e}); the pack exists, so its official requirements are unknown -- "
            f"regenerate it with `build-venue-templates` or remove the pack")
    official = data.get("official") if isinstance(data, dict) else None
    if not isinstance(official, dict):
        raise VenueProfileError(
            f"{struct_path}: the venue template pack carries no 'official' object; "
            f"regenerate it with `build-venue-templates`")
    official = _validated_official_requirements(official, struct_path)
    # A pack that pins ONLY declarations or ONLY a class file is still an
    # authoritative requirement set: discarding it dropped the venue's rule
    # instead of enforcing or reporting it (wave-2 F181).
    if not (official.get("sections") or official.get("mandatory_sections")
            or official.get("statements")
            or str(official.get("documentclass") or "").strip()):
        return {}
    _raw_norm = data.get("norm") if isinstance(data, dict) else None
    # `norm` is a hand-editable block like `official`; a list/scalar here used
    # to reach `.get` and raise AttributeError, hiding the broken pack instead
    # of naming structure.json as `_validated_official_requirements` does. An
    # explicit null keeps the documented "no advisory block" meaning, but a
    # falsy list/number is still a malformed block, not an absent one.
    if _raw_norm is not None and not isinstance(_raw_norm, dict):
        raise VenueProfileError(
            f"{struct_path}: the venue template pack's 'norm' block must be an object "
            f"(got {type(_raw_norm).__name__}); regenerate it with `build-venue-templates`")
    norm = _raw_norm if isinstance(_raw_norm, dict) else {}
    # Only an ABSENT/None block means "no advisory sections": a present falsy
    # scalar (0, "", false) is malformed, and the old `or []` erased it before
    # the shape check (F23/R03).
    _norm_sections = norm.get("sections")
    if _norm_sections is None:
        _norm_sections = []
    if not isinstance(_norm_sections, list) or any(
            not isinstance(s, dict) or not isinstance(s.get("title", ""), str)
            for s in _norm_sections):
        raise VenueProfileError(
            f"{struct_path}: the venue template pack's 'norm.sections' must be a list of "
            f"objects with string titles; regenerate it with `build-venue-templates`")
    advisory = [str(s.get("title") or "") for s in _norm_sections
                if str(s.get("title") or "").strip()]
    if advisory:
        official = dict(official)
        official["advisory_sections"] = advisory
    return official


_TEMPLATE_HEADING_KEY_RE = re.compile(r"[^a-z0-9]+")
# A CAPTION, not prose: the label and number must be followed by the caption's
# delimiter (|, :, an en/em dash, - or .) and then whitespace/end-of-line. The
# formatter's caption grammar states the same rule ("Table 3 shows ..." is a
# body sentence, not a caption); the earlier template pattern accepted that prose
# as a caption and fed it to the numbering check (F72).
_TEMPLATE_CAPTION_RE = re.compile(
    r"^\s*(?:(?:Supplementary|Suppl\.?)\s+)?"
    r"(Figure|Fig\.?|Table)\s*S?(\d{1,3})[A-Za-z]?\s*"
    r"(?:\||:|\u2014|\u2013|-|\.)(?=\s|$)",
    re.I)


def _heading_key(text) -> str:
    return _TEMPLATE_HEADING_KEY_RE.sub("", str(text or "").lower())


def _docx_style_ids(path: Path) -> list:
    """The style ids a DOCX declares, via the formatter module ([] when absent)."""
    mod = _format_module()
    fn = getattr(mod, "docx_style_ids", None)
    return fn(path) if fn is not None else []


def _docx_style_name_map(path: Path) -> dict:
    """{style id: declared style name} from a DOCX's word/styles.xml.

    Word style ids are arbitrary: a real Heading 1 may carry the id `H1` while
    its declared name is `heading 1`. The live `w:pStyle` value alone therefore
    cannot tell a heading from prose (wave-2 F174); this map resolves it. `{}`
    when styles.xml is absent/unreadable.

    The formatter's reader applies the untrusted-DOCX part/total budget and the
    DTD/entity refusal (the same guard as `docx_style_ids`); this wrapper must
    never bypass it with a direct `zipfile.read` on a submitted package.
    """
    mod = _format_module()
    fn = getattr(mod, "docx_style_name_map", None)
    return fn(path) if fn is not None else {}


_DOCX_HEADING_NAME_RE = re.compile(r"(?i)^heading\s*[1-9]$")


def _docx_heading_style(style_id, style_names=None) -> bool:
    """True when a paragraph's `w:pStyle` id/declared name denotes a heading."""
    sid = str(style_id or "").strip()
    if not sid:
        return False
    if _style_id_is_heading(sid):
        # A declared style name outranks a short id: a custom style whose id is
        # `H1` but whose styles.xml name is "Body Text" is prose, not a
        # heading (test_wave2_G8 C130). An undeclared `H1`/`heading1` is a
        # heading; a `HeadingN` id keeps the old unconditional behavior.
        if sid.lower().startswith("heading"):
            return True
        name = str((style_names or {}).get(sid) or "").strip()
        return not name or bool(_DOCX_HEADING_NAME_RE.match(name))
    name = str((style_names or {}).get(sid) or "").strip()
    return bool(name and _DOCX_HEADING_NAME_RE.match(name))


def _docx_front_matter_report(path: Path, template: Path = None, containers=()) -> dict:
    """Front-matter/header/footer facts for one DOCX (see the formatter module)."""
    mod = _format_module()
    fn = getattr(mod, "docx_front_matter_report", None)
    return fn(path, template, containers) if fn is not None else {}


def scan_template_conformance(sources: list, requirements: dict,
                              word_template: Path = None,
                              word_template_supplementary: Path = None,
                              word_template_cover: Path = None,
                              containers=(), manuscript_names=()) -> dict:
    """Code-side official-template conformance rows over a corpus.

    `sources` is the same [(dir, prefix, excluded_top)] shape the other scans
    take. Reports, never gates: a row names the requirement and the file that
    would satisfy it. Detects the LaTeX documentclass when one is required, each
    mandatory section (by heading/title text), the statement sections, the
    ARCHITECTURE order (section sequence and figure/table caption sequence) and,
    when a Word template is given, whether each .docx carries the template's
    style ids. A cover letter is measured against `word_template_cover` only:
    with none, it is skipped -- the manuscript template does not cover a letter.
    """
    req = requirements or {}
    mandatory = [str(s) for s in (req.get("mandatory_sections") or []) if str(s).strip()]
    statements = [str(s.get("label")) for s in (req.get("statements") or [])]
    want_class = str(req.get("documentclass") or "").strip()
    official_titles = [str(s.get("title") or "") for s in (req.get("sections") or [])
                       if isinstance(s, dict) and str(s.get("title") or "").strip()]
    advisory = [str(t) for t in (req.get("advisory_sections") or []) if str(t).strip()]

    def _section_key(value) -> str:
        """A heading label without its section number ("2.1 Results" -> results)."""
        return _heading_key(re.sub(r"^\s*\d+(?:\.\d+)*\s*[.)]?\s+", "",
                                   str(value or "")))

    # The official pack can yield a single parsable section (Frontiers). Then the
    # recent-practice order is the only usable architecture order; the rows say
    # which basis they used.
    order_basis = "official template"
    order_titles = official_titles
    if len(order_titles) < 2 and len(advisory) >= 2:
        order_titles, order_basis = advisory, "recent practice (advisory)"
    # The lookup key drops BOTH the section number and the punctuation, so a
    # numbered heading ("2. Methods") matches the template's "Methods" (F71).
    order_index = {}
    for i, t in enumerate(order_titles):
        order_index.setdefault(_section_key(t), i)

    have_class, texts, docs = "", [], set()
    tex_classes = {}            # doc -> documentclass declared in that file
    unparsed = []               # sources read_text_bounded refused (over budget/symlink)
    doc_headings = []           # (doc, title) in document order
    caption_rows = []           # (doc, is_table, number)
    docx_paths = {}             # doc -> Path
    seen_section_keys = set()   # every heading label in the MAIN manuscript(s)
    main_heading_texts = []     # main-role heading text, for statement blocks
    main_statement_texts = []   # main-role statement-block lead paragraphs

    def _statement_lead_label(line) -> str:
        """The label a statement-block lead paragraph starts with, else "".

        A required statement is often a block with a bold lead label
        ("**Funding.** This work ...") rather than a heading. Only the
        paragraph's LEAD label counts: a body sentence that merely contains
        the word is still prose (F050/F121).
        """
        s = str(line or "").strip()
        s = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", s)
        s = re.sub(r"^(?:\*{1,3}|_{1,3})", "", s)
        s = re.sub(r"^\\?(?:textbf|textit|emph)\{", "", s)

        def _separated(rest: str) -> bool:
            rest = re.sub(r"^(?:\*{1,3}|_{1,3})", "", rest)
            rest = re.sub(r"^\}", "", rest)
            # The label may be continued by its own qualifier ("Ethics
            # approval.", "Funding statement."); an unrelated continuing word
            # still fails because the separator must follow the qualifier.
            return bool(re.match(
                r"\s*(?:(?:approval|statement|section|policy|declaration|"
                r"disclosure|details|information)\s*)*[.:]", rest, re.I))

        # The requested label itself. Its own pattern may match only a prefix
        # ("ethic" / "acknowledg"), so a separator test after the pattern end
        # would reject the common "Ethics." / "Acknowledgements." lead.
        for _label in statements:
            lab = str(_label or "").strip()
            if lab and s.lower().startswith(lab.lower()) \
                    and _separated(s[len(lab):]):
                return lab
        # A synonym form from the pattern table ("Conflict of interest." for
        # "Competing interests"), with the match required to end a word.
        for _label, _pat in VENUE_STATEMENT_PATTERNS:
            m = _pat.match(s)
            if not m or (m.end() < len(s) and s[m.end()].isalnum()):
                continue
            if _separated(s[m.end():]):
                return _label
        return ""

    for src, prefix, excluded in sources:
        if not src.is_dir():
            continue
        for p in _iter_tree_files(src, follow_dir_links=True):
            if not p.is_file() or is_non_document_name(p.name) \
                    or is_bookkeeping_name(p.name):
                continue
            rel = p.relative_to(src).as_posix()
            if excluded and rel.split("/", 1)[0] in excluded:
                continue
            if is_non_manuscript_rel(rel):
                continue
            doc = prefix + rel
            ext = p.suffix.lower()
            # A COVER LETTER is not a manuscript: a heading or a declaration
            # sentence in the letter must not satisfy the manuscript's mandatory
            # section, required statement or architecture order (F73). It stays
            # in `docx_paths` so the style block can measure it against the
            # venue's COVER template (and only that one).
            role = package_document_role(p.name, manuscript_names)
            if ext in LENGTH_DOCX_EXTS:
                pairs = _docx_paragraphs_with_styles(p)
                if pairs is None:
                    # An unreadable DOCX is a REPORTED gap, not a silently
                    # compliant document (F74): the TeX/Markdown branches below
                    # already name the source they could not read.
                    unparsed.append(doc)
                    continue
                docx_paths[doc] = p
                if role == "cover":
                    continue
                # F050: a supplementary document's headings/statements/class
                # must not satisfy the MAIN manuscript's requirements.
                docs.add(doc)
                if role == "main":
                    texts.append("\n".join(text for text, _style in pairs))
                seen = set()
                style_names = _docx_style_name_map(p)
                for para, style in pairs:
                    line = para.strip()
                    # A required section must be a SECTION: a plain body
                    # paragraph whose whole text is "Results" is prose, not a
                    # heading. Word marks a heading with its paragraph style
                    # (the codebase's `Heading*` convention); the MD/TEX
                    # branches use their own heading regexes further down.
                    if _docx_heading_style(style, style_names):
                        skey = _section_key(line)
                        if skey and role == "main":
                            seen_section_keys.add(skey)
                            main_heading_texts.append(line)
                        if skey in order_index and skey not in seen:
                            seen.add(skey)
                            doc_headings.append((doc, order_titles[order_index[skey]]))
                    if role == "main" and _statement_lead_label(line):
                        main_statement_texts.append(line)
                    m = _TEMPLATE_CAPTION_RE.match(line)
                    if m:
                        caption_rows.append((doc, m.group(1).lower().startswith("tab"),
                                             int(m.group(2))))
            elif ext in LENGTH_TEX_EXTS:
                text = read_text_bounded(p)
                if text is None:
                    unparsed.append(doc)
                    continue
                text = _strip_source_markup(text, ".tex")
                if role == "cover":
                    continue
                docs.add(doc)
                if role == "main":
                    texts.append(text)
                for m in TEX_SECTION_RE.finditer(text):
                    skey = _section_key(m.group(2))
                    if skey and role == "main":
                        seen_section_keys.add(skey)
                        main_heading_texts.append(m.group(2))
                    if skey in order_index:
                        doc_headings.append((doc, order_titles[order_index[skey]]))
                for line in text.splitlines():
                    if role == "main" and _statement_lead_label(line):
                        main_statement_texts.append(line)
                    m = _TEMPLATE_CAPTION_RE.match(line)
                    if m:
                        caption_rows.append((doc, m.group(1).lower().startswith("tab"),
                                             int(m.group(2))))
                m = TEX_DOCCLASS_RE.search(text)
                if m and role == "main":
                    tex_classes.setdefault(doc, m.group(1).strip())
            elif ext in LENGTH_TEXT_EXTS:
                text = read_text_bounded(p)
                if text is None:
                    unparsed.append(doc)
                    continue
                text = _strip_source_markup(text, ".md")
                if role == "cover":
                    continue
                docs.add(doc)
                if role == "main":
                    texts.append(text)
                for m in MD_HEADING_RE.finditer(text):
                    skey = _section_key(m.group(2))
                    if skey and role == "main":
                        seen_section_keys.add(skey)
                        main_heading_texts.append(m.group(2))
                    if skey in order_index:
                        doc_headings.append((doc, order_titles[order_index[skey]]))
                for line in text.splitlines():
                    if role == "main" and _statement_lead_label(line):
                        main_statement_texts.append(line)
                    m = _TEMPLATE_CAPTION_RE.match(line)
                    if m:
                        caption_rows.append((doc, m.group(1).lower().startswith("tab"),
                                             int(m.group(2))))
    # The required documentclass is the MAIN manuscript's declaration, not the
    # first .tex in sorted order: a supplementary .tex with its own class used
    # to decide the verdict for the whole package (F33). Fall back to the first
    # declaring document only when no main-role document declares one.
    if tex_classes:
        mains = [doc for doc in tex_classes
                 if package_document_role(Path(doc).name, manuscript_names) == "main"]
        have_class = tex_classes[(mains or list(tex_classes))[0]]
    blob = "\n".join(texts)
    low = blob.lower()
    # A required STATEMENT is a section/block of its own, not any prose sentence
    # that happens to contain the word: match its pattern against the main-role
    # HEADINGS (a "Funding" / "Data availability" heading) and statement-block
    # LEAD PARAGRAPHS ("**Funding.** This work ..."), never the body.
    statement_blob = "\n".join(main_heading_texts + main_statement_texts)
    statement_low = statement_blob.lower()
    # A required section must be a SECTION: its label may not be satisfied by
    # the word appearing in a Results sentence somewhere in the corpus. Section
    # numbering is dropped, so "## 2. Materials and Methods" matches the
    # requirement "Materials and Methods".
    missing_sections = [s for s in mandatory
                        if _section_key(s) not in seen_section_keys]
    # A statement requirement matches by its PATTERN, not by the canonical
    # label: a template that says "Conflict of Interest" satisfies the
    # "Competing interests" requirement, and one that says "Data Availability
    # Statement" satisfies "Data availability".
    pats = {label: pat for label, pat in VENUE_STATEMENT_PATTERNS}
    missing_statements = [
        s for s in statements
        if not ((pats[s].search(statement_blob) if s in pats else None)
                or s.strip().lower() in statement_low)]
    # A required class cannot be satisfied by a corpus with NO LaTeX: `have_class`
    # stays "" for a Word-only submission, and treating that as "no check needed"
    # made the requirement silently disappear from both the evidence table and
    # the row list. The requirement is absent only when the venue states none.
    class_ok = (not want_class or have_class == want_class)
    # Architecture order: the first inversion per document, against the official
    # order (or the labelled advisory order when the official pack yields none).
    order_rows = []
    by_doc = {}
    for doc, title in doc_headings:
        by_doc.setdefault(doc, []).append(title)
    for doc, seq in sorted(by_doc.items()):
        for i in range(len(seq)):
            inversion = next((j for j in range(i + 1, len(seq))
                              if order_index.get(_section_key(seq[j]), -1)
                              < order_index.get(_section_key(seq[i]), -1)), None)
            if inversion is not None:
                order_rows.append(
                    f"{doc}: section {seq[inversion]!r} appears after {seq[i]!r} "
                    f"(order basis: {order_basis}: {' > '.join(order_titles)})")
                break
    # Figure/table labels: first occurrences must be ascending and gap-free PER
    # SEQUENCE. Figures are numbered per submission unit: the main manuscript and
    # each supplementary file carry their own numbering, so a supplement's
    # "Figure 1" after the main text's "Figure 2" is not a main-text defect (F75).
    # The main-role documents form ONE sequence (a manuscript may be split across
    # files); every other role/document is its own sequence.
    label_rows = []
    caption_groups = {}
    for doc, is_table, number in caption_rows:
        role = package_document_role(Path(doc).name, manuscript_names)
        group = "main" if role == "main" else doc
        caption_groups.setdefault((group, is_table), []).append(number)
    for (group, is_table), nums in sorted(caption_groups.items()):
        label = "Table" if is_table else "Figure"
        where = "" if group == "main" else f" in {group}"
        first = []
        for n in nums:
            if n not in first:
                first.append(n)
        if first and first != sorted(first):
            label_rows.append(
                f"{label} captions are out of order{where}: first occurrences {first}")
        if first:
            gaps = sorted(set(range(1, max(first) + 1)) - set(first))
            if gaps:
                label_rows.append(f"{label} numbering has gaps{where}: {gaps}")
    # Word template styles: every corpus .docx must carry the ids of the
    # template that governs ITS role (main / supplementary / cover letter).
    word_styles_missing = []
    word_template_rows = []
    front_rows = []
    if word_template is not None or word_template_supplementary is not None \
            or word_template_cover is not None:
        main_ids = set(_docx_style_ids(Path(word_template))) if word_template else set()
        supp_ids = (set(_docx_style_ids(Path(word_template_supplementary)))
                    if word_template_supplementary is not None else set())
        cover_ids = (set(_docx_style_ids(Path(word_template_cover)))
                     if word_template_cover is not None else set())
        # A template that cannot be read (or declares no style ids at all) leaves
        # its style/front-matter requirement UNANSWERED; the old gate on
        # `main_ids or supp_ids or cover_ids` silently skipped the whole block and
        # reported word_template_ok (F74). Only when the formatter module is
        # absent is the check impossible for every role, and then no row is
        # invented for one template alone.
        if _format_module() is not None:
            for _role, _tpl, _ids in (("main", word_template, main_ids),
                                      ("supplementary", word_template_supplementary, supp_ids),
                                      ("cover letter", word_template_cover, cover_ids)):
                if _tpl is not None and not _ids:
                    word_template_rows.append(
                        f"word template unreadable or declaring no styles ({_role}): "
                        f"{Path(_tpl).name}; its style and front-matter requirements could "
                        f"not be checked")
        if main_ids or supp_ids or cover_ids:
            for doc, path in sorted(docx_paths.items()):
                role = package_document_role(doc, manuscript_names)
                if role == "cover":
                    if word_template_cover is None:
                        continue        # no cover-letter template: not a gap
                    want, want_tpl = cover_ids, word_template_cover
                elif role == "supp":
                    want = supp_ids or main_ids
                    want_tpl = (word_template_supplementary
                                if supp_ids else word_template)
                elif role == "main":
                    want, want_tpl = main_ids, word_template
                else:
                    continue
                if not want or want_tpl is None:
                    continue
                missing = sorted(want - set(_docx_style_ids(path)))
                if missing:
                    word_styles_missing.append({"document": doc, "missing": missing[:12],
                                                "missing_count": len(missing)})
                fm = _docx_front_matter_report(path, want_tpl, containers)
                for row in (fm or {}).get("rows") or []:
                    front_rows.append(f"{doc}: {row}")
    conforms = (bool(req) and not missing_sections and not missing_statements and class_ok
                and not order_rows and not label_rows and not word_styles_missing
                and not word_template_rows and not front_rows and not unparsed)
    return {"official": bool(req), "required": {"documentclass": want_class,
                                                "mandatory_sections": mandatory,
                                                "statements": statements},
            "found": {"documentclass": have_class, "documents": sorted(docs)},
            "unparsed": sorted(unparsed),
            "missing_sections": missing_sections, "missing_statements": missing_statements,
            "class_ok": class_ok, "order_basis": order_basis,
            "order_rows": order_rows, "label_rows": label_rows,
            "word_styles_missing": word_styles_missing,
            "word_template_ok": not word_styles_missing and not word_template_rows,
            "word_template_rows": word_template_rows,
            "front_matter_rows": front_rows,
            "conforms": conforms,
            "note": ("advisory, code-side: a row names a requirement the official template "
                     "demands and the corpus does not show; the review disposes it"
                     if req else "no official template pack for this venue")}


def venue_profiles_write_dir(root=None) -> Path:
    """Where `add-venue` writes: `<root>/venue_profiles/` when a root is given,
    else the venue_profiles/ directory shipped next to this script."""
    dirs = venue_profile_search_dirs(root)
    return dirs[0] if dirs else Path(VENUE_PROFILES_DIRNAME)


#: Names that document a downloaded corpus, not a published manuscript or a
#: journal template. A README's headings must not become an advisory norm or an
#: authoritative mandatory section (wave-2 F188); the corpus-wide README rule
#: (`is_non_manuscript_rel`) cannot see a bare `LICENSE.md`/`NOTICE.txt`.
_EXEMPLAR_METADATA_STEMS = frozenset({
    "readme", "license", "licence", "copying", "notice", "manifest",
    "changelog", "contributing", "code_of_conduct",
})


def _is_exemplar_metadata_file(p: Path) -> bool:
    """True for a corpus documentation/metadata file, never a manuscript."""
    return p.stem.strip().lower() in _EXEMPLAR_METADATA_STEMS


def _exemplar_files(dirp: Path, include_official_support: bool = False) -> list:
    """Every supported MANUSCRIPT/TEMPLATE exemplar file under one corpus dir.

    `include_official_support` admits the journal's own template/class files
    (`.dotx`, `.cls`, `.sty`, `.bst`) from a `<venue>.official/` dir: without
    them the authoritative skeleton was never derived from the very files
    README calls authoritative (F047). A symlinked corpus root is refused here
    too, so a caller that passes one cannot enumerate outside files.
    """
    if Path(dirp).is_symlink() or not Path(dirp).is_dir():
        return []
    out = []
    for p in sorted(dirp.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        rel = p.relative_to(dirp).as_posix()
        if is_non_manuscript_rel(rel) or _is_exemplar_metadata_file(p):
            continue
        suf = p.suffix.lower()
        if suf in VENUE_EXEMPLAR_TEXT_SUFFIXES or suf in VENUE_EXEMPLAR_DOCX_SUFFIXES:
            out.append(p)
        elif include_official_support and suf in (".dotx", ".cls", ".sty", ".bst"):
            out.append(p)
    return out


_MD_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def _strip_markdown_fences(text: str) -> str:
    """`text` without its fenced code blocks (line structure kept).

    A fenced `## Results` is CODE, not a heading: leaving it in the raw text
    satisfied a mandatory-section requirement the live manuscript did not
    contain (wave-2 F183).
    """
    out = []
    fence = ""
    for line in (text or "").splitlines(keepends=True):
        m = _MD_FENCE_OPEN_RE.match(line)
        if not fence:
            if m:
                fence = m.group(1)[0]
                out.append("\n" if line.endswith("\n") else "")
                continue
            out.append(line)
            continue
        if m and m.group(1)[0] == fence:
            fence = ""
        out.append("\n" if line.endswith("\n") else "")
    return "".join(out)


def _strip_source_markup(text: str, suffix: str) -> str:
    """A source document without TeX comments / Markdown fenced code."""
    if suffix == ".tex":
        return strip_tex_comment(text)
    if suffix in (".md", ".markdown", ".txt"):
        return _strip_markdown_fences(text)
    return text


def _sections_from_text(text: str, suffix: str) -> list:
    """[(level, title)] in reading order, from a .tex or markdown/text body."""
    text = _strip_source_markup(text, suffix)
    if suffix == ".tex":
        return [(_TEX_LEVELS.get(kind, 1), title.strip())
                for kind, title in TEX_SECTION_RE.findall(text) if title.strip()]
    if suffix in (".md", ".markdown", ".txt"):
        # Markdown levels are normalized to the LaTeX convention: the first.
        # '.txt' is a declared exemplar suffix and the same heading grammar is
        # the only structured form a plain-text transcript carries; treating it
        # as unsupported made the pack derive from an empty structure.
        # `#` heading is the TITLE (dropped below), `##` is a top-level section
        # (level 1), `###` a subsection (level 2), ...
        raw = [(len(hashes), title.strip())
               for hashes, title in MD_HEADING_RE.findall(text) if title.strip()]
        heads = [(max(1, lvl - 1), title) for lvl, title in raw]
        if raw and raw[0][0] == 1:
            heads = heads[1:]      # the leading `#` heading is the TITLE
        return heads
    return []


def _docx_exemplar_text(path: Path):
    """[(level, title)] + full text from a .docx, or None when unreadable."""
    mod = _format_module()
    if mod is None:
        return None
    try:
        with zipfile.ZipFile(path) as pkg:
            # The formatter's bounded, entity-guarded reader and shared
            # UTF-16-aware decoder: a large compressed part must not be
            # decompressed whole, and a UTF-16 template must still parse.
            problem = mod._docx_zip_problem(pkg)
            if problem:
                return None
            xml = mod.ooxml_part_text(
                mod._docx_xml_part_guarded(pkg, "word/document.xml"))
    # RuntimeError is what `zipfile` raises for an ENCRYPTED entry and
    # NotImplementedError for an unsupported compression method: neither is an
    # OSError/BadZipFile/KeyError, so a reader that answers "unreadable" must
    # name them (see `paper_docx_format.analyse_package`).
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError,
            NotImplementedError, zlib.error, EOFError):
        return None
    sections, lines = [], []
    style_names = _docx_style_name_map(path)
    for _s, _e, frag in mod.paragraphs(xml):
        text = mod.text_of(frag).strip()
        if not text:
            continue
        lines.append(text)
        style = mod.elem_val(mod.ppr_of(frag), "pStyle") or ""
        # Use the shared predicate, exactly like every other pipeline reader:
        # a legal case-insensitive/H1/bare-level id is a heading here too (F063).
        if not _docx_heading_style(style, style_names):
            continue
        style_name = style if str(style).lower().startswith("heading") \
            else (style_names.get(style) or style)
        m = re.match(r"(?i)^heading\s*([1-4])$",
                     str(style_name).replace("-", "").replace(" ", ""))
        if not m:
            m = re.match(r"(?i)^h?([1-4])$", str(style).strip())
        if m:
            sections.append((int(m.group(1)), text))
    return sections, "\n".join(lines)


def extract_manuscript_structure(path: Path) -> dict:
    """The structure of ONE exemplar: sections, abstract, statements, hash.

    Structure ONLY: the prose is never stored in the pack. An unsupported or
    unreadable file is reported as `skipped` by the caller.
    """
    suffix = path.suffix.lower()
    sections, text = [], ""
    if suffix in VENUE_EXEMPLAR_TEXT_SUFFIXES:
        text = read_text_bounded(path, errors="replace")
        if text is None:
            return {"skipped": "unreadable"}
        text = _strip_source_markup(text, suffix)
        sections = _sections_from_text(text, suffix)
        if not sections:
            # An exemplar that yields no sections is not a structure record: it
            # would raise n_exemplars while contributing nothing to the norm.
            return {"skipped": "no section headings could be parsed"}
        abstract = bool(TEX_ABSTRACT_RE.search(text) if suffix == ".tex"
                        else MD_ABSTRACT_RE.search(text))
    elif suffix in VENUE_EXEMPLAR_DOCX_SUFFIXES:
        parsed = _docx_exemplar_text(path)
        if parsed is None:
            return {"skipped": "docx text could not be extracted (paper_docx_format.py missing "
                               "or not a readable .docx)"}
        sections, text = parsed
        abstract = any(lvl == 1 and t.strip().lower() == "abstract" for lvl, t in sections)
    else:
        return {"skipped": f"unsupported suffix {suffix!r}"}
    statements = [label for label, pat in VENUE_STATEMENT_PATTERNS if pat.search(text)]
    try:
        _sha = sha256_file(path)
    except OSError:
        return {"skipped": "unreadable"}
    return {"file": path.name, "format": suffix.lstrip("."), "sha256": _sha,
            "sections": [{"level": lvl, "title": title} for lvl, title in sections],
            "abstract": bool(abstract), "statements": statements}


def structure_norm(records: list) -> dict:
    """The ADVISORY norm: modal section order, presence counts, statements.

    Ordering is by MEAN POSITION (a section's average index across the
    exemplars that carry it), so a section most exemplars put first comes
    first; ties break alphabetically. Presence counts are reported next to the
    order so the reader sees how strong each part of the norm is.
    """
    n = len(records)
    positions, spellings, counts = {}, {}, {}
    for rec in records:
        # A section is present in an EXEMPLAR at most once, at its FIRST
        # position: counting every repeated heading made one exemplar that repeats
        # "Results" report present=2 with n_exemplars=1 and shifted the mean
        # position, which could invert the advisory order (F76). This is the same
        # per-record de-duplication official_skeleton applies (F40).
        seen_in_record = set()
        for i, sec in enumerate(rec.get("sections") or []):
            if int(sec.get("level") or 0) != 1:
                # The modal order is the TOP-LEVEL order; subsections belong to
                # their parent and are reported in structure.json only.
                continue
            key = str(sec.get("title") or "").strip().lower()
            if not key or _is_guidance_title(sec.get("title")):
                continue
            if _section_is_statement(sec.get("title")):
                # Statement sections are reported under "Statement placement",
                # not in the body-section order.
                continue
            if key in seen_in_record:
                continue
            seen_in_record.add(key)
            counts[key] = counts.get(key, 0) + 1
            positions.setdefault(key, []).append(i)
            spellings.setdefault(key, {})
            spellings[key][sec["title"].strip()] = spellings[key].get(sec["title"].strip(), 0) + 1
    order = sorted(counts, key=lambda k: (sum(positions[k]) / len(positions[k]), k))
    sections = [{"title": max(spellings[k], key=spellings[k].get),
                 "present": counts[k], "n_exemplars": n,
                 "mean_position": round(sum(positions[k]) / len(positions[k]), 2)}
                for k in order]
    statements = []
    for label, _pat in VENUE_STATEMENT_PATTERNS:
        c = sum(1 for r in records if label in (r.get("statements") or []))
        if c:
            statements.append({"label": label, "present": c, "n_exemplars": n})
    return {"n_exemplars": n, "sections": sections, "statements": statements,
            "abstract_present": sum(1 for r in records if r.get("abstract")),
            "formats": sorted({str(r.get("format")) for r in records if r.get("format")}),
            "exemplars": records}


def _section_is_statement(title) -> bool:
    """True when a section TITLE names one of the template's statement blocks."""
    low = str(title or "").strip().lower()
    return bool(low) and any(pat.search(low) for _label, pat in VENUE_STATEMENT_PATTERNS)


def render_architecture_summary(venue_id: str, norm: dict, official: dict = None) -> str:
    """The structure summary the prompts embed: OFFICIAL first, advisory norm second."""
    off = official or {}
    L = [f"# Venue structure -- {venue_id}", ""]
    if off.get("sections") or off.get("mandatory_sections"):
        L += ["## OFFICIAL journal template (AUTHORITATIVE)", "",
              f"Derived by CODE from {off.get('n_samples') or 0} file(s) of the venue's OWN "
              f"template pack"
              + (f" (class `{off['documentclass']}`)" if off.get("documentclass") else "")
              + ". STRUCTURE ONLY.", "",
              "| # | section | present | mandatory |", "|---|---|---|---|"]
        mandatory = {m.lower() for m in (off.get("mandatory_sections") or [])}
        for i, s in enumerate(off.get("sections") or [], 1):
            L.append(f"| {i} | {s['title']} | {s['present']}/{s['n_samples']} | "
                     + ("YES" if s["title"].lower() in mandatory else "") + " |")
        if off.get("mandatory_sections"):
            L += ["", "Mandatory sections (must exist): "
                  + ", ".join(off["mandatory_sections"]) + "."]
        if off.get("statements"):
            shown = {}
            for title in off.get("statement_sections") or []:
                for label, pat in VENUE_STATEMENT_PATTERNS:
                    if label not in shown and pat.search(title):
                        shown[label] = title
            L += ["", "Statement sections the template carries:", ""]
            for s in off["statements"]:
                L.append(f"- {s['label']} ({s['present']}/{s['n_samples']}"
                         + (f"; template heading: {shown[s['label']]}"
                            if s["label"] in shown else "") + ")")
        L += ["", "Rules: use the journal's template/class and its styles; the mandatory "
              "sections must be present; declaration blocks use the template's own wording; "
              "content the template requires but the manuscript cannot supply becomes a "
              "manual item for the author, never invented text.", ""]
    n = norm.get("n_exemplars") or 0
    if norm.get("sections"):
        L += [f"## Recent-practice structure (ADVISORY, {n} exemplar manuscript(s))", "",
              f"Derived by CODE from {n} exemplar manuscript(s) downloaded from the venue's own "
              f"published articles (formats: {', '.join(norm.get('formats') or []) or 'n/a'}). "
              f"STRUCTURE ONLY: no prose was copied.", "",
              "| # | section | present | mean position |", "|---|---|---|---|"]
        for i, s in enumerate(norm.get("sections") or [], 1):
            L.append(f"| {i} | {s['title']} | {s['present']}/{s['n_exemplars']} | "
                     f"{s['mean_position']:g} |")
        if norm.get("abstract_present"):
            L.append("")
            L.append(f"- Abstract: present in {norm['abstract_present']}/{n} exemplar(s).")
        if norm.get("statements"):
            L += ["", "Statement placement (recent practice):", ""]
            for s in norm["statements"]:
                L.append(f"- {s['label']}: {s['present']}/{s['n_exemplars']}")
        L += ["", "This part is ADVISORY: it fills what the official template leaves open and "
              "never overrides it; no section is added or removed merely to match it."]
    if not L[-1]:
        L.pop()
    return "\n".join(L)


def _skeleton_key(title) -> str:
    """The agreement key two skeleton titles are the same requirement by."""
    words = re.findall(r"[a-z0-9]+", str(title).lower())
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)


def _skeleton_titles(norm: dict, official: dict = None) -> list:
    """The skeleton order: the OFFICIAL sections as the backbone, completed by
    the advisory norm's sections (inserted at their modal positions).

    With no official section evidence the skeleton carries the advisory titles
    and, when the venue carries none either, NO body-section order at all: the
    venue stated none, so inventing an IMRAD order would be a rule the venue did
    not state (F66). An operator-pinned mandatory section is always a skeleton
    title, even when no sampled template shows it (F68).
    """
    off = list((official or {}).get("sections") or [])
    adv = list(norm.get("sections") or [])

    key = _skeleton_key

    pinned = [str(m).strip() for m in ((official or {}).get("mandatory_sections") or [])
              if str(m).strip()]
    if not off:
        merged = [s["title"] for s in adv]
        seen = {key(t) for t in merged}
        word_sets = [set(key(t).split()) for t in merged]
    else:
        merged = [s["title"] for s in off]
        # The insert position must be found in the list that GROWS, never in `off`:
        # once one advisory section was inserted, index `i` of `off` no longer names
        # the same slot of `merged`, so a later advisory section landed BEFORE its
        # predecessor (Ethics 0.5, Data availability 0.6 -> the 0.6 section came
        # first). `merged_pos` carries each merged slot's mean_position in parallel.
        merged_pos = [float(o.get("mean_position", 99)) for o in off]
        seen = {key(t) for t in merged}
        word_sets = [set(key(t).split()) for t in merged]
        for a in adv:
            title = a["title"]
            k = key(title)
            if k in seen:
                continue
            if len(k.split()) == 1 and any(k in ws for ws in word_sets):
                # A one-word variant ("Methods", "Conclusion") is folded into the
                # fuller heading already present.
                continue
            idx = len(merged)
            for i, pos in enumerate(merged_pos):
                if float(a.get("mean_position", 99)) <= pos:
                    idx = i
                    break
            merged.insert(idx, title)
            merged_pos.insert(idx, float(a.get("mean_position", 99)))
            seen.add(k)
            word_sets.append(set(k.split()))
    # A pinned mandatory section is a REQUIREMENT: it is appended verbatim (only
    # an exact same-key title already present suppresses it) so the emitted
    # skeleton carries the section the pack's conformance scan will demand.
    for title in pinned:
        k = key(title)
        if not k or k in seen:
            continue
        merged.append(title)
        seen.add(k)
        word_sets.append(set(k.split()))
    return merged


def _skeleton_statements(norm: dict, official: dict = None) -> list:
    off = official or {}
    if off.get("statement_sections"):
        # The template's OWN wording for the declaration blocks wins over the
        # canonical labels.
        return list(off["statement_sections"])
    if off.get("statements"):
        return [s["label"] for s in off["statements"]]
    return [s["label"] for s in (norm.get("statements") or [])]


def render_word_template(venue_id: str, norm: dict, official: dict = None) -> str:
    """A Word-oriented skeleton: heading levels + statement placeholders."""
    off = official or {}
    titles = _skeleton_titles(norm, off)
    mandatory = {m.lower() for m in (off.get("mandatory_sections") or [])}
    L = [f"<!-- Word template skeleton for venue '{venue_id}'. Structure only; replace every "
         f"placeholder. Word styles: use the Title style for the manuscript title, Heading 1 "
         f"for top-level sections and Heading 2 for subsections, so the generated .docx "
         f"carries a navigable outline and the pack readers (which treat Heading 1 as a "
         f"top-level section) see the same hierarchy."
         + (" The sections marked [MANDATORY] come from the journal's OWN template: they must "
            "exist. Use the styles the journal's .dotx/.docx template provides."
            if off.get("sections") or off.get("mandatory_sections") else "")
         + " -->", "",
         "# <Manuscript title>", ""]
    if not titles:
        # F66: no official and no advisory section evidence. The venue stated no
        # section order, so the skeleton asserts none instead of inventing an
        # IMRAD architecture the venue never required.
        L += ["<!-- No section evidence: neither the venue's official template nor its "
              "exemplar manuscripts carries a usable section heading, so this skeleton "
              "asserts NO body-section order. Follow the venue's author guidelines for "
              "the section set; never invent one. -->", ""]
    # A statement label that is already a skeleton title is the SAME
    # requirement: emitting it again duplicated a pinned statement section in
    # the generated skeleton (wave-2 F177).
    title_keys = {_skeleton_key(t) for t in titles}
    statement_labels = [l for l in _skeleton_statements(norm, off)
                        if _skeleton_key(l) not in title_keys]
    for title in titles:
        mark = " [MANDATORY]" if title.strip().lower() in mandatory else ""
        if title.strip().lower() in ("abstract",):
            L += [f"## Abstract{mark}", "", "<Abstract: one paragraph, no citations.>", ""]
            continue
        L += [f"## {title}{mark}", "", f"<{title} text.>", ""]
    for label in statement_labels:
        L += [f"## {label}", "", f"<{label} statement.>", ""]
    L += ["<!-- End of template. The section list follows the journal's OWN template when one "
          "is present, otherwise the venue's recent-practice order; when neither tier carries "
          "section evidence this skeleton asserts no body-section order. Adjust only where the "
          "manuscript's content or the venue's guidelines require it. -->"]
    return "\n".join(L)


_TEX_TITLE_ESCAPES = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
    "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
    "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}


def _tex_title_escape(text) -> str:
    r"""Escape a section TITLE for `\section{...}`.

    A venue heading such as "Results & Discussion" made pdflatex reject the
    generated skeleton (a misplaced alignment tab), and a '%' commented out the
    closing brace. The skeleton is generated code, so it must quote its data.
    """
    return "".join(_TEX_TITLE_ESCAPES.get(ch, ch) for ch in str(text or ""))


def render_latex_template(venue_id: str, norm: dict, official: dict = None) -> str:
    """A LaTeX skeleton: the journal's class/section order when one is known."""
    off = official or {}
    titles = _skeleton_titles(norm, off)
    title_keys = {_skeleton_key(t) for t in titles}
    statement_labels = [l for l in _skeleton_statements(norm, off)
                        if _skeleton_key(l) not in title_keys]
    docclass = str(off.get("documentclass") or "").strip()
    L = ["% LaTeX template skeleton for venue '" + venue_id + "'.",
         "% Structure only: replace the placeholders with the manuscript's own content."]
    if docclass:
        L += [f"% The journal's OWN template uses \\documentclass{{{docclass}}}; keep it (and "
              f"the class file the template ships).",
              f"\\documentclass{{{docclass}}}"]
    else:
        L += ["% No official class file was found: use the journal's template class here.",
              "\\documentclass[11pt]{article}"]
    L += ["\\usepackage[utf8]{inputenc}",
          "\\usepackage{graphicx}",
          "\\usepackage{amsmath}",
          "",
          "\\title{<Manuscript title>}",
          "\\author{<Authors>}",
          "\\date{}",
          "",
          "\\begin{document}",
          "\\maketitle",
          ""]
    if not titles:
        # F66: no section evidence -> assert none, never invent an IMRAD order.
        L += ["% No section evidence: neither the venue's official template nor its exemplar "
              "manuscripts carries a usable section heading, so no body-section order is "
              "asserted here. Follow the venue's author guidelines for the section set.", ""]
    for title in titles:
        low = title.strip().lower()
        if low == "abstract":
            L += ["\\begin{abstract}", "<Abstract: one paragraph, no citations.>", "\\end{abstract}",
                  ""]
            continue
        safe_title = _tex_title_escape(title)
        L += [f"\\section{{{safe_title}}}", f"% <{safe_title} text.>", ""]
    for label in statement_labels:
        safe_label = _tex_title_escape(label)
        L += [f"\\section*{{{safe_label}}}", f"% <{safe_label} statement.>", ""]
    L += ["\\end{document}"]
    return "\n".join(L)


def build_venue_templates(venue_id, root=None, profiles_dir=None, exemplar_dir=None,
                          official_dir=None) -> dict:
    """Generate the pinned structure-only pack for one venue.

    Inputs: the venue's OFFICIAL template files
    (`<venue-id>.official/`, AUTHORITATIVE) and/or the exemplar manuscripts
    (`<venue-id>.manuscripts/`, ADVISORY). Deterministic (no timestamps): the
    same inputs produce byte-identical files, and MANIFEST.json pins every input
    and output by sha256, plus the downloaders' source provenance, so a run that
    embedded the summary can be reproduced and audited.
    """
    vid = str(venue_id or "").strip().lower()
    if not vid:
        die("build-venue-templates needs a venue id")
    if not VENUE_ID_RE.match(vid):
        # The id is joined into the pack path below; a path separator would write
        # outside the profile store (F78). Refuse it exactly as the profile
        # loader refuses it.
        die(f"build-venue-templates: invalid venue id {venue_id!r}: letters, digits, "
            f"'.', '_', '+', '-' only", code=2)
    src_dirs = []
    if exemplar_dir:
        src_dirs = [Path(exemplar_dir)]
    else:
        if profiles_dir:
            local = Path(profiles_dir) / f"{vid}{VENUE_EXEMPLAR_SUFFIX}"
            if local.is_dir():
                src_dirs.append(local)
        src_dirs.extend(d for d in venue_exemplar_dirs(vid, root) if d not in src_dirs)
    write_dir = (Path(profiles_dir) if profiles_dir
                 else (src_dirs[0].parent if src_dirs else venue_profiles_write_dir(root)))
    off_dirs = ([Path(official_dir)] if official_dir
                else venue_official_dirs(vid, root, profiles_dir))
    files = []
    for d in src_dirs:
        files.extend(_exemplar_files(d))
    records, skipped = [], []
    for p in files:
        rec = extract_manuscript_structure(p)
        if rec.get("skipped"):
            skipped.append({"file": p.name, "why": rec["skipped"]})
        else:
            records.append(rec)
    off_files = []
    off_archives = []
    for d in off_dirs:
        off_files.extend(_exemplar_files(d, include_official_support=True))
        off_archives.extend(p for p in sorted(d.rglob("*.zip")) if p.is_file())
    off_records, off_skipped = [], []
    # The pack builder has no selected run type: use the profile's DEFAULT type
    # names. Feeding EVERY type in made a second article-type template
    # (a Letter to the Editor) a manuscript sample, which emptied the venue's
    # mandatory-section set and re-admitted its boilerplate as venue-wide
    # statements -- the very defect F067/F068 removed.
    _tmpl_names = _normalized_article_type_names(
        _profile_for_template_names(vid, root, profiles_dir))
    for p in off_files:
        # EVERY suffix, not only .docx: a Cover_Letter.tex is a deliverable too,
        # and its letter boilerplate used to enter the venue's authoritative
        # statements table as manuscript structure.
        if docx_document_role(p.name, _tmpl_names) == "cover":
            # A cover-letter template is a deliverable, not a manuscript
            # skeleton: parsing its salutation/recipient lines as "mandatory
            # sections" would corrupt the venue's requirements.
            off_skipped.append({"file": p.name,
                                "why": "cover-letter template (not a manuscript skeleton)"})
            continue
        rec = extract_official_template(p)
        if rec.get("skipped"):
            off_skipped.append({"file": p.name, "why": rec["skipped"]})
        else:
            # The sample's ROLE travels with its structure: a supplementary
            # template's headings must not veto the main samples' mandatory
            # sections (F67). The same name rule the rest of the pipeline uses
            # classifies it; cover templates were already skipped above.
            rec["role"] = docx_document_role(p.name, _tmpl_names)
            off_records.append(rec)
    explicit = None
    for d in off_dirs:
        p = d / VENUE_OFFICIAL_REQUIREMENTS
        if p.is_symlink():
            die(f"{p}: the operator's pinned official requirements must be a regular file, "
                f"not a symlink; fix or remove that file")
        if p.is_file():
            try:
                explicit = _validated_explicit_requirements(
                    json.loads(read_regular_file(p, max_bytes=MAX_JSON_BYTES).decode("utf-8")),
                    str(p))
            except (OSError, UnicodeDecodeError, ValueError) as e:
                # requirements.json is AUTHORITATIVE about the sections this
                # venue ALWAYS requires. Treating an unreadable pin as "no pin"
                # silently dropped those sections from the pack (F197): fail the
                # build instead, naming the file.
                die(f"{p}: the operator's pinned official requirements cannot be read "
                    f"({e}); fix or remove that file (an unreadable pin must not "
                    f"silently drop the mandatory sections it records)")
            break
    if not records and not off_records:
        looked = [str(d) for d in src_dirs + off_dirs]
        return {"venue": vid, "exemplars": 0, "official": 0, "skipped": skipped + off_skipped,
                "written": [], "looked": looked,
                "note": "no readable official template and no readable exemplar manuscripts "
                        "were found"
                        + (f" under {', '.join(looked)}" if looked else "")}
    norm = structure_norm(records)
    official = official_skeleton(off_records, explicit)
    out_dir = write_dir
    pack = out_dir / f"{vid}{VENUE_TEMPLATE_SUFFIX}"
    pack.mkdir(parents=True, exist_ok=True)
    payload = {
        VENUE_STRUCTURE_FILE: json.dumps({"venue": vid, "official": official, "norm": norm},
                                         indent=2,
                                         sort_keys=True) + "\n",
        VENUE_NORM_FILE: render_architecture_summary(vid, norm, official) + "\n",
        VENUE_WORD_TEMPLATE: render_word_template(vid, norm, official) + "\n",
        VENUE_LATEX_TEMPLATE: render_latex_template(vid, norm, official) + "\n",
    }
    manifest = {"venue": vid, "pipeline_version": VERSION,
                "generated_from": [{"file": r["file"], "sha256": r["sha256"],
                                    "format": r.get("format")} for r in records],
                "official_files": [{"file": r["file"], "sha256": r["sha256"],
                                    "format": r.get("format")} for r in off_records],
                "skipped": skipped + off_skipped,
                "files": {}}
    # The downloader's own provenance (source URL/DOI/license/retrieval date per
    # article) travels into the pack's manifest, so the norm can be audited back
    # to the exact public sources it was derived from.
    prov = None
    for d in src_dirs:
        p = d / "manifest.json"
        if p.is_symlink() or not p.is_file():
            continue
        try:
            prov = json.loads(read_regular_file(p, max_bytes=MAX_JSON_BYTES).decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            prov = None
        break
    if prov is not None:
        manifest["sources"] = prov
    for d in off_dirs:
        p = d / "manifest.json"
        if p.is_symlink() or not p.is_file():
            continue
        try:
            manifest["official_sources"] = json.loads(
                read_regular_file(p, max_bytes=MAX_JSON_BYTES).decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            pass
        break
    for name, text in payload.items():
        p = pack / name
        write_text_atomic(p, text)
        manifest["files"][name] = sha256_file(p)
    write_json_atomic(pack / VENUE_PACK_MANIFEST, manifest)
    return {"venue": vid, "exemplars": len(records), "official": len(off_records),
            "official_archives": [p.name for p in off_archives],
            "skipped": skipped + off_skipped,
            "pack": str(pack), "files": sorted(payload) + [VENUE_PACK_MANIFEST],
            "norm_sections": _skeleton_titles(norm, official),
            "mandatory_sections": official.get("mandatory_sections") or [],
            "documentclass": official.get("documentclass") or "",
            "written": sorted(payload)}


VENUE_NORM_RULES = """\
=== VENUE TEMPLATE / STRUCTURE (read together with the venue profile) ===

The excerpt below was derived by CODE (structure only: section order, the class file, abstract
and statement placement; no prose was copied). Two tiers, with different authority:

  * **The OFFICIAL journal template is AUTHORITATIVE.** When the excerpt names one: use the
    journal's own template/class and its styles, keep every MANDATORY section it lists, keep the
    declaration blocks it provides (use its own wording for them), and do not invent a section
    order that contradicts it. A requirement the template demands but the manuscript cannot
    supply (e.g. an ethics statement that does not apply) becomes a precise MANUAL item for the
    author -- never invented text. The venue's author guidelines (the profile) still come first
    where they state a number or a rule the template does not.
  * **The recent-practice part is ADVISORY.** It fills what the official template leaves open
    (e.g. how the body is usually organised). Follow it only where it serves the content; never
    add empty sections to match it, and never let it override the official template.

  * NEVER copy sentences, headings' phrasing or paragraph text from any published article or
    from a template's sample manuscript: structure and boilerplate declarations only, and the
    manuscript's prose must be its authors' own.
  * Neither tier is a gate or a score by itself: the code-side conformance rows in
    `work/OFFICIAL_TEMPLATE.md` are evidence for the review's J5/M20 disposition, and no
    finding may rest on a descriptive deviation alone. A missing MANDATORY section or a wrong
    class file is a real conformance finding; a deviation from the ADVISORY part is recorded
    under J5 with one sentence and is allowed.
  * ARCHITECTURE AND FORMATTING FOLLOW THE TEMPLATE when the venue ships one: the
    section/subsection set and their ORDER, the declaration blocks, the figure/table labels and
    their order, and the fonts, paragraph spacing, indentation and heading styles all come from
    the template's own file. A read-only copy is staged in `venue_template/` and every produced
    manuscript / supplementary .docx is restyled into the template's styles by the code-side
    normalizer before the postcheck -- keep those styles and never re-copy the previous
    venue's. (The cover letter is the exception: see the next bullet.)
  * THE COVER LETTER IS NOT A MANUSCRIPT DOCUMENT: the manuscript template's front matter and
    styles cover the manuscript. When the venue ships its own cover-letter template the letter is
    built in that file; when it ships none, the letter follows the journal's own cover-letter /
    scope-statement guidance (the profile records the source) and then established academic
    convention for a submission letter (recipient block, date, salutation, body, closing and
    signature) -- the manuscript template is NEVER applied to it, and its styles are never
    demanded of it.
  * THE FIRST PAGE, THE TYPE SCALE AND THE HEADING DEPTH COME FROM THE TEMPLATE: use its title
    style (as centered as the template renders it), its author-list/front-matter style (as bold
    as the template renders it), the affiliation/correspondence block it carries, ONE
    "Keywords: ..." line and the template's UNNUMBERED abstract front matter; section numbering
    starts with the first body section. Do not create heading levels deeper than the template's
    own document uses (never a sub-sub-section such as 2.2.1 when the template stops at 2.2).
    The template's first-page header (logo) and its page-number footer are part of the
    deliverable, not decoration.
  * THE FIRST-PAGE BLOCK IS THE TEMPLATE'S OWN, IN ITS ORDER AND SPACING: one title line, ONE
    author-list line, the affiliation lines in the spacing the template itself uses, then ONE
    correspondence block -- the label "* Correspondence:" in the weight the template uses, followed by a line break, the
    corresponding author's name (when the source marks a lead contact or a
    corresponding author), another line break and the email -- then ONE "Keywords: ..." line and
    the unnumbered "Abstract" heading with its paragraph. Fold a separate "Lead contact" /
    "Corresponding author" line into that block instead of leaving it as its own paragraph, and
    never keep the old publisher's "Highlights"/"Summary"/"Motivation" containers.
  * STYLE AND ARCHITECTURE FALL BACK IN LEVELS -- move to the NEXT level only for what the
    current level leaves UNSPECIFIED: (1) the TEMPLATE files above are the first authority;
    (2) anything they do not pin follows the journal's/venue's OFFICIAL GUIDELINES on its own
    website (the run's profile records the source it was built from -- see the pack's
    `sources`/`guidelines_source` -- and the prompt's guideline note); (3) anything still
    unstated at that level follows ESTABLISHED ACADEMIC CONVENTION -- e.g. table text one step
    smaller than the body text, single-spaced inside the table, the caption in the body font at
    body size, a table that breaks across pages repeating its header row. Record which level
    each such choice came from in the package's report. Never invent a requirement no level
    states, never let level (1) override level (2) for something the template leaves open, and
    never leave a style unset.
  * CONTAINER HEADINGS THAT BELONG TO ANOTHER PUBLISHER'S TEMPLATE (for example "Lead contact",
    "Resource availability", "Materials availability", "Method details", or a bare "Key
    resources" heading) are not part of this venue's structure: fold their content into the
    template's own sections (Methods subsections, Statements, or the tables/figures area) and
    place each table caption on the side the venue profile's `tables.caption` policy states
    (before, after or any); when the profile declares no rule, the template decides.
@@TRANSFER@@

@@NORM@@
"""

VENUE_TRANSFER_RULES = """
  * **TRANSFER MODE (new journal, no response letter):** the target venue's official template
    REPLACES the previous venue's. Treat the old class file/styles, old section names, old
    declaration wording, old reference style and old figure/supplementary conventions as
    findings to remove, and verify the new venue's mandatory sections and statements exist.
    Answer the review concerns from `human-review-feedback/` (and from
    `llm-review-feedback/` when the corpus carries the pre-filtered LLM review) where they still
    apply; never depend on a response letter. The human area's child `original_submission/`,
    when present, is the manuscript version those reviewers actually saw -- evidence for
    understanding a concern, never the current submission and never a source of text to copy.
    Every remaining LLM-review finding is a real concern (its false positives were filtered out
    upstream), never noise to dismiss."""


def venue_norm_block(venue_id, root=None, transfer: bool = False,
                     manuscript_names=None) -> str:
    """The template/norm prompt block for one venue, or "" when it has no pack."""
    pack = venue_pack_dir(venue_id, root)
    if pack is None:
        return ""
    norm_path = pack / VENUE_NORM_FILE
    if norm_path.is_symlink():
        raise VenueProfileError(
            f"{norm_path}: the venue template pack's {VENUE_NORM_FILE} must be a regular "
            f"file, not a symlink; regenerate the pack with `build-venue-templates` or "
            f"remove it")
    try:
        raw_summary = read_regular_file(norm_path, max_bytes=MAX_JSON_BYTES)
    except FileNotFoundError:
        return ""
    except OSError as e:
        raise VenueProfileError(
            f"{norm_path}: the venue template pack's {VENUE_NORM_FILE} cannot be read "
            f"({e}); regenerate the pack with `build-venue-templates` or remove it") from e
    try:
        summary = raw_summary.decode("utf-8").strip()
    except UnicodeDecodeError as e:
        # The pack EXISTS, so an undecodable summary is a BROKEN pack (not a
        # venue without one): the same contract official_template_requirements()
        # enforces for structure.json.  Letting the UnicodeDecodeError escape
        # killed every prompt-rendering command with a traceback instead.
        raise VenueProfileError(
            f"{norm_path}: the venue template pack's {VENUE_NORM_FILE} is not "
            f"valid UTF-8 ({e}); regenerate the pack with `build-venue-templates` or "
            f"remove it") from e
    digest = hashlib.sha256(raw_summary).hexdigest()
    # Venue-pack prose is DATA: hold its `@@` sequences out of the second
    # template pass, or a literal `@@TRANSFER@@` in the pack was replaced (or
    # deleted) as syntax (F033).
    text = (VENUE_NORM_RULES.replace("@@NORM@@", escape_prompt_data(summary))
            .replace("@@TRANSFER@@", VENUE_TRANSFER_RULES if transfer else ""))
    text = restore_venue_literals(text)
    files = (official_template_files(venue_id, root, manuscript_names=manuscript_names)
             if venue_templates_enabled() else {})
    word = files.get("word") or {}
    latex = files.get("latex") or {}
    if word or latex:
        lines = ["", "TEMPLATE FILES FOR THIS RUN (the producing/reviewing sandboxes carry a "
                     "read-only `venue_template/` copy of the venue's own files, and their render "
                     "-- when this machine could make one -- is staged for the visual pass under "
                     "`visual_template/`):",
                     "  * READ THE TEMPLATE FILES YOURSELF -- they are this run's authority for "
                     "architecture and formatting, whatever your role: the REVIEW and the AUDIT "
                     "dispose every template-conformance row (OFFICIAL_TEMPLATE.md) against "
                     "these files and never invent a rule they do not state; the REWRITE, "
                     "REVISE and INTEGRATE agents keep the template's styles, numbering, "
                     "bullets/indentation and furniture while they edit content; the JUDGE "
                     "compares the package's own render with `visual_template/` side by side "
                     "(title page, running head/logo, footers, heading depth, caption placement) "
                     "in its visual record. Every decision must be checkable against these "
                     "files: a claim about a \"journal rule\" that neither the template nor the "
                     "venue's official guidelines states is a defect of the claim."]
        if word.get("main"):
            lines.append(f"  * Word (.docx): venue_template/word/{Path(word['main']).name}"
                         + (f"; supplementary: venue_template/word/"
                            f"{Path(word['supplementary']).name}" if word.get("supplementary")
                            else "")
                         + (f"; cover letter: venue_template/word/"
                            f"{Path(word['cover']).name}" if word.get("cover") else ""))
        lines.append(
            "  * THE MANUSCRIPT TEMPLATES DO NOT COVER THE COVER LETTER. When the "
            "venue ships a cover-letter template it is restyled into it; otherwise the "
            "letter follows the journal's own cover-letter / scope-statement guidance "
            "(the profile records it) and then established academic convention for a "
            "submission letter -- never the manuscript template's Title/Author/Abstract "
            "front matter.")
        if latex.get("sample"):
            lines.append(f"  * LaTeX: venue_template/latex/{Path(latex['sample']).name}"
                         + ("; class: " + ", ".join(Path(p).name for p in latex.get("cls") or [])
                            if latex.get("cls") else "")
                         + ("; bibliography style: "
                            + ", ".join(Path(p).name for p in latex.get("bst") or [])
                            if latex.get("bst") else ""))
        try:
            _prof = load_venue_profile(venue_id, root=root)
            _source = str((_prof.data.get("prompt") or {}).get("guidelines_source") or "").strip()
            _cguide = cover_letter_guidance_clause(cover_letter_guidance(_prof))
        except VenueProfileError:
            _source, _cguide = "", ""
        if _source:
            lines.append(f"  * The venue's official guidance this run records: {_source}")
        if _cguide:
            lines.append(f"  * The cover letter's recorded guideline basis: {_cguide}")
        lines.append("  * Every produced MANUSCRIPT / SUPPLEMENTARY .docx is restyled into its "
                     "Word template's styles and theme by the code-side normalizer before the "
                     "postcheck -- the cover letter is NOT, unless this venue ships a cover-letter "
                     "template. Keep the template's heading styles, statement names, and figure/"
                     "table label order; do not reintroduce the previous venue's styles.")
        if word.get("main"):
            lines.append("  * `visual_template/<role>/` holds the templates' own PDF and page "
                         "images (`manifest.json` names the renderer and each document's page "
                         "count): compare your render side by side with them and name each "
                         "template document and its page count in the visual-inspection record.")
        text += "\n" + "\n".join(lines)
    return text + f"\n\n(pack: {pack} -- {VENUE_NORM_FILE} sha256 {digest[:16]})"


def venue_norm_for(ctx: "Ctx") -> str:
    """The template/structure block for ONE root, with the mode's transfer rules."""
    if getattr(ctx, "root", None) is None:
        return ""                      # a stub/partial context carries no root-local profiles
    return venue_norm_block(venue_id_of(ctx), ctx.root,
                            transfer=(journal_mode_of(ctx) == JOURNAL_MODE_TRANSFER),
                            manuscript_names=article_type_manuscript_names(ctx))


def venue_word_templates(ctx: "Ctx") -> dict:
    """The venue's official Word templates: {"main", "supplementary", "cover"}.

    Empty when the venue ships no `.official` Word template; passed to the
    formatter so every produced .docx is restyled into the journal's own
    template instead of merely being described to the agents. A venue that
    ships no cover-letter template simply has no "cover" entry: the normalizer
    then leaves the letter to the guideline/academic-convention chain and never
    applies the manuscript template to it.
    """
    root = getattr(ctx, "root", None)
    if root is None:
        return {}                      # a stub/partial context carries no root-local profiles
    if not venue_templates_enabled():
        return {}                      # operator opt-out (PAPER_VENUE_TEMPLATES=0)
    res = official_template_files(venue_id_of(ctx), root,
                                  manuscript_names=article_type_manuscript_names(ctx))
    word = res.get("word") or {}
    out = {}
    for key in ("main", "supplementary", "cover"):
        if word.get(key):
            out[key] = Path(word[key])
    return out


def _ctx_cfg(ctx) -> dict:
    if isinstance(ctx, dict):
        return ctx
    cfg = getattr(ctx, "cfg", None)
    return cfg if isinstance(cfg, dict) else {}


def venue_containers(ctx: "Ctx") -> tuple:
    """The foreign-publisher block headings THIS venue declares (may be empty).

    A profile lists the other publisher's blocks its own submission must not
    keep ("Lead contact", "Key resources", ...). The formatter stays agnostic:
    it only ever sees this tuple, and a venue that declares none gets no
    container rule at all.
    """
    prof = venue_profile_of(ctx, required=False)
    if prof is None:
        return ()
    return tuple(str(c) for c in (prof.data.get("foreign_container_headings") or ()) if str(c))


def venue_id_of(ctx=None) -> str:
    """The venue id a root (or a config dict) records, or the default venue."""
    cfg = _ctx_cfg(ctx)
    vid = str(cfg.get("venue") or "").strip().lower()
    return vid or DEFAULT_VENUE


# The display-rule inheritance (`_snapshot_profile`) reads the venue's profile
# file when a snapshot predates the `tables`/`figures` fields. That lookup runs
# ONCE per (root, venue, missing fields) per process: `format_policy_of` is on
# every scan and every stage postcheck, and re-reading + re-parsing the profile
# JSON on each call measurably slowed whole rounds down. A profile file edited
# in the MIDDLE of one command is therefore not picked up by an already-cached
# lookup -- re-run the command, as with every other recorded-rule change.
_DISPLAY_RULE_INHERIT_CACHE: dict = {}
# The VenueProfileError (as a message) that stopped an inheritance lookup, kept
# beside the cached result so a caller can REPORT it instead of silently running
# with fewer rules than the recorded profile states (F195).
_DISPLAY_RULE_INHERIT_ERRORS: dict = {}


def _inherited_display_rules(venue_id: str, root, missing: tuple,
                             problems: list = None) -> dict:
    """The shipped profile's display rules a pre-schema snapshot may inherit.

    `problems`, when given, receives the reason a lookup failed: the snapshot
    then keeps running rule-free, but the caller can name the cause (F195).
    """
    key = (str(root), venue_id, missing)
    if key in _DISPLAY_RULE_INHERIT_CACHE:
        err = _DISPLAY_RULE_INHERIT_ERRORS.get(key)
        if err and problems is not None:
            problems.append(err)
        return _DISPLAY_RULE_INHERIT_CACHE[key]
    inherited: dict = {}
    inherit_error = None
    try:
        fresh = load_venue_profile(venue_id, root=root)
    except VenueProfileError as e:
        fresh = None          # no readable file: the snapshot keeps running rule-free
        inherit_error = (
            f"the venue profile file for {venue_id!r} could not be read, so the recorded "
            f"snapshot's display/measured rules were NOT inherited: {e}; fix that file or "
            f"re-record the snapshot with `set-venue {venue_id}`")
    if fresh is not None:
        if "tables" in missing and fresh.declares_table_rule:
            inherited["tables"] = copy.deepcopy(fresh.tables)
        if "figures" in missing and fresh.declares_figure_rule:
            inherited["figures"] = copy.deepcopy(fresh.figures)
        # The reference-entry preference, the numbering convention and the
        # leftover-phrase list are the same kind of field: they did not exist
        # when a pre-2026-10-09 snapshot was recorded, and a root that carries
        # none of them would scan with fewer rules than the postcheck does.
        # Inherit each one ONLY when the snapshot does not carry its key.
        if "references" in missing and (fresh.data.get("references") or {}):
            inherited["references"] = copy.deepcopy(fresh.data["references"])
        if "numbering" in missing and str(fresh.data.get("numbering") or ""):
            inherited["numbering"] = str(fresh.data["numbering"])
        if "leftover_phrases" in missing and (fresh.data.get("leftover_phrases") or ()):
            inherited["leftover_phrases"] = copy.deepcopy(
                list(fresh.data["leftover_phrases"]))
        # The raster-text and image-DPI floors and the foreign-heading list were
        # added after the first snapshots: a pre-schema root kept FMT-IM6 and
        # FMT-IM4 (and the foreign-heading scan) switched off forever.
        if "figure_text" in missing and (fresh.data.get("figure_text") or {}):
            inherited["figure_text"] = copy.deepcopy(fresh.data["figure_text"])
        if "image_dpi" in missing and (fresh.data.get("image_dpi") or {}):
            inherited["image_dpi"] = copy.deepcopy(fresh.data["image_dpi"])
        # The venue's own sentence/paragraph length bars: a snapshot recorded
        # before the field existed must inherit them, or a declared FMT-T9c/
        # FMT-T9i limit becomes an advisory gap forever (F191).
        if "style_limits" in missing and (fresh.data.get("style_limits") or {}):
            inherited["style_limits"] = copy.deepcopy(fresh.data["style_limits"])
        # The page budget is the same kind of venue rule: a snapshot recorded
        # before F14 carries no key, so without this a budget later added to the
        # profile file would be ignored until `set-venue` re-recorded the root.
        if "page_budget" in missing and isinstance(fresh.data.get("page_budget"), dict):
            inherited["page_budget"] = copy.deepcopy(fresh.data["page_budget"])
        if "foreign_container_headings" in missing and (
                fresh.data.get("foreign_container_headings") or ()):
            inherited["foreign_container_headings"] = copy.deepcopy(
                list(fresh.data["foreign_container_headings"]))
        # The M19 counting convention is the same kind of field: a snapshot
        # recorded before it existed would count every venue with the NBT
        # Article convention, including a Frontiers root (which counts Methods).
        if "counting" in missing:
            if fresh.data.get("counting"):
                inherited["counting"] = copy.deepcopy(fresh.data["counting"])
        # A TYPE's own block (NBT's Brief Communication counts the abstract,
        # references and legends) must travel too: the venue-level block is
        # the default type's, so a Brief root that inherited only that would
        # silently count like an Article. This is collected even when the
        # snapshot already carries a venue-level `counting` block: a legacy
        # root recorded after article-type support but before per-type counting
        # (it lacks newer schema keys) carries the Article block at the top and
        # `counting: null` on every type, so the type's own rule could never
        # reach it (F06). `_snapshot_profile` applies it only to such legacy
        # snapshots; a complete modern snapshot's explicit null stays
        # authoritative (F01).
        type_counting = {str(t.get("id")): copy.deepcopy(t["counting"])
                         for t in (fresh.data.get("article_types") or [])
                         if isinstance(t, dict) and t.get("counting")}
        if type_counting:
            inherited["_type_counting"] = type_counting
    if inherit_error is not None:
        _DISPLAY_RULE_INHERIT_ERRORS[key] = inherit_error
        if problems is not None:
            problems.append(inherit_error)
    _DISPLAY_RULE_INHERIT_CACHE[key] = inherited
    return inherited


def _snapshot_profile(cfg: dict, venue_id: str, root=None, problems: list = None):
    """The profile snapshot recorded in the config, when it matches the id.

    A snapshot recorded BEFORE the `tables`/`figures` schema existed carries no
    display rule at all, and the recorded snapshot normally wins over the files
    on disk. That would leave a root created earlier with no rule forever, so
    those fields -- and only those -- are inherited from the venue's own profile
    file, each one only when the snapshot does not carry its key at all (a
    snapshot that carries an explicit block, including an empty one, is
    authoritative, and re-recording with `set-venue` keeps working as before).
    The M19 counting convention inherits the same way, INCLUDING each article
    type's own block when that type counts differently from the venue default.
    """
    if "venue_profile" not in cfg:
        # Only an ABSENT key means "no snapshot" (a root created before the
        # key existed). A present value of any other type is a broken recorded
        # rule set, never a reason to adopt the mutable profile file (F176).
        return None
    snapshot = cfg.get("venue_profile")
    if not isinstance(snapshot, dict):
        if problems is not None:
            problems.append(
                f"the recorded venue profile snapshot in pipeline_config.json is not a "
                f"JSON object (got {type(snapshot).__name__}); re-record it with "
                f"`set-venue {venue_id}`")
        return None
    missing = tuple(k for k in ("tables", "figures", "references", "numbering",
                                "leftover_phrases", "counting", "figure_text",
                                "image_dpi", "style_limits",
                                "foreign_container_headings", "page_budget")
                    if k not in snapshot)
    # A PER-TYPE counting block is inherited independently of the venue-level
    # keys; the lookup only needs to run when one of the two is actually
    # missing. A complete snapshot with a readable profile must not be reported
    # as an inheritance failure just because the file was removed (F020).
    _article_types = snapshot.get("article_types")
    # A per-type counting block is inherited only for a genuinely LEGACY
    # snapshot: one that lacks core schema keys and records no per-type block
    # at all (`counting: null` on every type), the shape written before
    # per-type counting existed (F06). A complete modern snapshot's explicit
    # null is authoritative: normalize_venue_profile records `"counting": null`
    # on a type that states no convention, and treating that as missing let a
    # later profile-file edit change the recorded snapshot's counting rules
    # (F01). An entry that does not CARRY the key is legacy in either shape.
    _type_entries = ([entry for entry in _article_types
                      if isinstance(entry, dict)]
                     if isinstance(_article_types, list) else [])
    # Only the keys that existed with the counting schema determine whether a
    # snapshot is legacy for per-type counting. `page_budget` was added later
    # (and is unrelated to counting), so a snapshot missing ONLY that key is
    # still modern and its explicit per-type counting (including null) is
    # authoritative, not overwritten from the mutable profile file (F14).
    _core_schema_keys = ("tables", "figures", "references", "numbering",
                         "leftover_phrases", "counting", "style_limits",
                         "foreign_container_headings")
    _legacy_type_counting = (
        any(k not in snapshot for k in _core_schema_keys)
        and not any(entry.get("counting") for entry in _type_entries))

    def _inherits_type_counting(entry) -> bool:
        if not isinstance(entry, dict):
            return False
        if "counting" not in entry:
            return True
        return _legacy_type_counting and entry.get("counting") is None

    _needs_type_counting = any(_inherits_type_counting(entry)
                               for entry in _type_entries)
    # Inheritance from the profile FILE is a best effort for an older snapshot.
    # A file that was deleted/moved later must not turn a usable recorded
    # snapshot into a --strict-venue failure: the README promises the snapshot
    # wins. The lookup still fills what it can when the file IS readable; its
    # failure is not a snapshot problem (F020).
    # An inheritance failure is reported when the profile FILE exists but is
    # unreadable (an operator-facing damage, F195); a file that was deleted or
    # moved later must not fail a usable recorded snapshot (F020).
    _profile_file_present = False
    try:
        _profile_file_present = bool(
            root is not None
            and (Path(root) / "venue_profiles" / f"{venue_id}.json").is_file())
    except (OSError, TypeError):
        _profile_file_present = False
    inherited = (_inherited_display_rules(
                     venue_id, root, missing,
                     problems=problems if (_profile_file_present or root is None) else [])
                 if (missing or _needs_type_counting) else {})
    if inherited:
        inherited = dict(inherited)
        type_counting = inherited.pop("_type_counting", None)
        snapshot = dict(snapshot)
        snapshot.update(inherited)
        if type_counting and isinstance(snapshot.get("article_types"), list):
            snapshot["article_types"] = [
                dict(entry,
                     counting=copy.deepcopy(type_counting[str(entry.get("id"))]))
                if (_inherits_type_counting(entry)
                    and str(entry.get("id")) in type_counting) else entry
                for entry in snapshot["article_types"]]
    try:
        prof = VenueProfile(snapshot, origin="recorded snapshot")
    except VenueProfileError as e:
        # A snapshot that is PRESENT but cannot be normalized is a broken
        # recorded rule set, not "no snapshot": the caller must not silently
        # adopt whatever the profile file now says (F190).
        if problems is not None:
            problems.append(
                f"the recorded venue profile snapshot in pipeline_config.json cannot be "
                f"used: {e}; re-record it with `set-venue {venue_id}`")
        return None
    if prof.id != venue_id:
        # README's compatibility table promises the config wins when the
        # recorded snapshot names another venue. Ignore the snapshot here so
        # `venue_profile_base` loads the config's venue; `venue_config_findings`
        # reports the disagreement (the p01 mismatch note) and tells the
        # operator to re-record it. Returning None WITH a problem made the
        # config-wins branch unreachable and every prompt-rendering command
        # refuse instead.
        return None
    return prof


def venue_profile_base(ctx=None):
    """(profile, load error) for the root's venue, WITHOUT the recorded type.

    The article type is applied by `venue_profile_of` on top. An UNKNOWN
    recorded type must not make the venue itself look broken: the status/
    findings surfaces need the base profile so they can print the
    `set-article-type` remedy instead of "select another venue".
    """
    cfg = _ctx_cfg(ctx)
    venue_id = venue_id_of(ctx)
    root = getattr(ctx, "root", None)
    snapshot_problems: list = []
    prof = _snapshot_profile(cfg, venue_id, root=root, problems=snapshot_problems)
    if prof is not None:
        if snapshot_problems:
            # The snapshot itself is usable; inheritance could not read the
            # profile file, so name that instead of running rule-free silently.
            prof.snapshot_problems = list(snapshot_problems)
        return prof, None
    if snapshot_problems:
        # A recorded snapshot that cannot be normalized must not be replaced
        # by the current profile file: that would silently change the root's
        # rule set (F190). Report it, and let `venue_profile_of` refuse.
        return None, VenueProfileError("; ".join(snapshot_problems))
    try:
        return load_venue_profile(venue_id, root=root), None
    except VenueProfileError as e:
        return None, e


def venue_profile_of(ctx=None, required: bool = True):
    """The root's venue profile.

    The snapshot recorded at setup/set-venue time WINS over the files on disk:
    a root keeps enforcing the rules it was configured with even if the shipped
    profiles are edited or the profile file is deleted later. With `required`
    false the caller gets None instead of an exception, which is what `status`
    needs to report a broken configuration.

    The ARTICLE TYPE the root records is applied on top: the same venue with
    `set-article-type brief-communication` reads the Brief Communication limits,
    not the Article ones. A root that records none keeps the profile's default
    type (the pre-article-type behaviour).
    """
    prof, load_err = venue_profile_base(ctx)
    if prof is None:
        if required:
            raise load_err
        return None
    cfg = _ctx_cfg(ctx)
    wanted = str(cfg.get("article_type") or "").strip().lower()
    if not wanted or wanted == prof.article_type_id:
        return prof
    try:
        return prof.with_article_type(wanted)
    except VenueProfileError:
        if required:
            raise
        return None


def journal_of(ctx=None) -> str:
    """The configured journal: the config's, else the profile's default, else ""."""
    cfg = _ctx_cfg(ctx)
    name = str(cfg.get("journal") or "").strip()
    if name:
        return name
    prof = venue_profile_of(ctx, required=False)
    if prof is None:
        # The venue may be fine while only the recorded ARTICLE TYPE is bad:
        # the profile's default journal is still the configured one.
        prof, _err = venue_profile_base(ctx)
    return prof.default_journal if prof is not None else ""


def venue_summary(ctx) -> str:
    """One line naming the venue, the journal and where the profile came from."""
    prof = venue_profile_of(ctx, required=False)
    venue = venue_id_of(ctx)
    journal = journal_of(ctx) or "(not set)"
    if prof is None:
        base, _err = venue_profile_base(ctx)
        if base is not None:
            return (f"venue={base.id} (\"{base.label}\", {base.describe_origin()}) -- the "
                    f"recorded article type is INVALID (run `set-article-type <id>`), "
                    f"journal={journal}")
        return (f"venue={venue or '(missing)'} (UNRESOLVED), "
                f"journal={journal}")
    return (f"venue={prof.id} (\"{prof.label}\", {prof.describe_origin()}), "
            f"article type={prof.article_type} (`{prof.article_type_id}`), "
            f"journal={journal}")


def venue_status_lines(ctx) -> list:
    """The venue/journal lines `status`, `setup` and the decision report print."""
    prof, load_err = venue_profile_base(ctx)
    venue = venue_id_of(ctx)
    journal = journal_of(ctx)
    lines = []
    if prof is None:
        _why = f" ({load_err})" if load_err else ""
        lines.append(f"venue:         {venue or '(missing)'}  -- UNRESOLVED "
                     f"(run `set-venue <id>`; `set-venue --list` shows the ids){_why}")
    else:
        type_error = None
        wanted = str(_ctx_cfg(ctx).get("article_type") or "").strip().lower()
        if wanted and wanted != prof.article_type_id:
            try:
                prof = prof.with_article_type(wanted)
            except VenueProfileError as e:
                type_error = e
        lines.append(f"venue:         {prof.id} (\"{prof.label}\", {prof.describe_origin()})")
        if type_error is not None:
            lines.append(f"article type:  {wanted!r}  -- UNRESOLVED ({type_error}); "
                         f"run `set-article-type <id>` (`set-article-type --list` shows the "
                         f"labels). The lines below describe the profile's default type "
                         f"{prof.article_type!r} until it is repaired.")
        else:
            lines.append(f"article type:  {prof.article_type} (`{prof.article_type_id}`"
                         + ("" if prof.carries_article_numbers()
                        else "; the profile carries no word limits for it, so the stages "
                             "count and name the venue's own numbers")
                     + ")")
        limits = prof.length_limits()
        if limits["abstract"].get("cap") is None and limits["main text"].get("cap") is None:
            lines.append("limits (M19):  no abstract/main-text cap in this venue profile "
                         "(counts are recorded; the target journal's own guidelines are the bar)")
        else:
            # A venue may configure only ONE of the two caps (Frontiers does):
            # interpolating the raw None printed "abstract <= None" as if it
            # were a limit.
            _caps = {k: ("no cap" if limits[k].get("cap") is None
                         else str(limits[k].get("cap")))
                     for k in ("abstract", "main text")}
            lines.append(f"limits (M19):  abstract <= {_caps['abstract']}, "
                         f"main text <= {_caps['main text']} "
                         f"({prof.length_limits_source})")
        for key, label, rules in (("tables", "tables", "FMT-TB"), ("figures", "figures",
                                                                   "FMT-FG")):
            block = prof.data.get(key) or {}
            if not _declares_display_rule(block):
                lines.append(f"{label} ({rules}): this venue profile declares no {label} rule "
                             f"(counts are reported; no placement/caption is gated)")
                continue
            bits = []
            if block.get("placement") == "end":
                bits.append(f"{label}: together at the end of the manuscript")
            elif block.get("placement") == "inline":
                bits.append(f"{label}: in the body, where cited")
            if block.get("caption") in ("before", "after"):
                bits.append(f"caption {block['caption']} the {label[:-1]}")
            elif block.get("caption") == "any":
                bits.append(f"caption side not pinned ({label[:-1]})")
            n_special = len(block.get("special") or [])
            if n_special:
                bits.append(f"{n_special} special {label[:-1]}(s) this venue exempts")
            if not bits:
                bits.append("no placement/caption pinned")
            lines.append(f"{label} ({rules}): " + "; ".join(bits)
                         + f"  ({block.get('source') or 'venue profile'})")
    missing = 'not set -- the prompts say "the target journal"; run `set-journal <name>`'
    lines.append(f"journal:       {journal or '(' + missing + ')'}")
    return lines


def venue_block(ctx) -> dict:
    """The venue/journal block decision.json and the report carry."""
    prof = venue_profile_of(ctx, required=False)
    return {"venue": venue_id_of(ctx),
            "journal": journal_of(ctx),
            "article_type": (prof.article_type if prof is not None else None),
            "article_type_id": (prof.article_type_id if prof is not None else None),
            "article_carries_numbers": (prof.carries_article_numbers()
                                        if prof is not None else None),
            "label": prof.label if prof is not None else None,
            "origin": prof.describe_origin() if prof is not None else None,
            "length_limits": prof.length_limits() if prof is not None else None,
            "caption_limit": caption_limit_of(ctx),
            "notes": list(getattr(ctx, "venue_notes", []) or []),
            "problems": list(getattr(ctx, "venue_problems", []) or []),
            "profile": prof.to_dict() if prof is not None else None}


def venue_config_findings(ctx) -> tuple:
    """(notes, problems) for a root's venue/journal configuration.

    Notes are informational and always printed; problems are fatal only under
    `--strict-venue`, except for an unresolvable venue, which the commands that
    must render a prompt refuse outright (see venue_profile_of).
    """
    notes, problems = [], []
    cfg = _ctx_cfg(ctx)
    recorded = str(cfg.get("venue") or "").strip().lower()
    if not recorded:
        notes.append(f"no venue recorded in {Path(getattr(ctx, 'cfg_path', 'pipeline_config.json')).name}: "
                     f"using the default venue {DEFAULT_VENUE!r} (the pipeline's pre-venue "
                     f"behaviour). Run `set-venue <venue>` to make it explicit.")
    prof, load_err = venue_profile_base(ctx)
    if prof is None:
        # Distinguish "no profile by that name" from "the file is there but it
        # cannot be used": the operator's next step is different.
        if load_err is not None and load_err.unknown:
            problems.append(unknown_venue_message(recorded or DEFAULT_VENUE,
                                                  getattr(ctx, "root", None)))
        elif load_err is not None:
            problems.append(f"the venue profile selected by this root cannot be used: "
                            f"{load_err}\n"
                            f"       Fix the file, or select another venue with "
                            f"`set-venue <id>` (`set-venue --list` shows the ids).")
        else:                               # pragma: no cover -- base returned a profile
            problems.append(unknown_venue_message(recorded or DEFAULT_VENUE,
                                                  getattr(ctx, "root", None)))
        return notes, problems
    problems.extend(getattr(prof, "snapshot_problems", []) or [])
    # Apply the recorded article type only when it is VALID. An unknown type is
    # not a broken venue: the article-type block below names the
    # `set-article-type` remedy, while a profile that does not need that type
    # still supplies every other rule.
    _recorded_type = str(cfg.get("article_type") or "").strip().lower()
    if _recorded_type and _recorded_type in prof.article_type_ids():
        prof = prof.with_article_type(_recorded_type)
    snapshot = cfg.get("venue_profile")
    if isinstance(snapshot, dict) and str(snapshot.get("id") or "").strip().lower() != prof.id:
        problems.append(f"the recorded profile snapshot names venue "
                        f"{str(snapshot.get('id'))!r} but the config selects {prof.id!r}; "
                        f"re-run `set-venue {prof.id}` to re-record it.")
    # ---- the article type ------------------------------------------------
    recorded_type = str(cfg.get("article_type") or "").strip().lower()
    type_ids = prof.article_type_ids()
    if not recorded_type:
        notes.append(f"no article type recorded: using the venue profile's default type "
                     f"{prof.article_type!r} (`{prof.article_type_id}`). Run "
                     f"`set-article-type <id>` to make it explicit.")
    elif recorded_type not in type_ids:
        problems.append(f"unknown article type {recorded_type!r} for venue {prof.id!r}: the "
                        f"profile carries {', '.join(type_ids)}. Run "
                        f"`set-article-type <id>` (`set-article-type --list` shows the "
                        f"labels).")
    else:
        if not prof.carries_article_numbers(recorded_type):
            notes.append(f"the venue profile carries no word limits for the "
                         f"{prof._type_entry(recorded_type)['label']!r} type: every stage "
                         f"counts and names the venue's own numbers instead of borrowing "
                         f"another type's caps.")
    journal = str(cfg.get("journal") or "").strip()
    if not journal:
        journal = prof.default_journal
    if not journal:
        problems.append("no journal configured: the prompts say \"the target journal\" and the "
                        "venue's rule set still applies. Run `set-journal <name>` to name it.")
    elif not prof.journal_matches(journal):
        known = ", ".join(prof.known_journals()) or "no names, but a pattern is declared"
        problems.append(f"the journal {journal!r} is not one of the journals venue profile "
                        f"{prof.id!r} describes ({known}). Set the venue that matches the journal "
                        f"(`set-venue <id>`) or the journal the venue describes "
                        f"(`set-journal <name>`).")
    _state = getattr(ctx, "state", None)
    if not isinstance(_state, dict):
        _state = {}
    state_cfg = _state.get("config")
    if state_cfg is None:
        state_cfg = {}
    elif not isinstance(state_cfg, dict):
        # A JSON-VALID non-object `config` passed every shape check in the
        # loader and got here, where `state_cfg.get` died with a bare
        # AttributeError on every command that opens the root (F126). Refuse
        # with the same actionable damaged-registry message the loader uses for
        # its other containers.
        die(f"state.json is damaged: 'config' must be an object (got "
            f"{type(state_cfg).__name__}).\n"
            f"       {getattr(ctx, 'state_path', 'state.json')}\n"
            f"       Restore state.json from a backup.")
    mirrored = str(state_cfg.get("venue") or "").strip().lower()
    if mirrored and mirrored != recorded:
        notes.append(f"state.json records venue {mirrored!r} but pipeline_config.json selects "
                     f"{recorded!r}: the config file wins (`set-venue` re-mirrors it).")
    # The mirror carries every key `setup`/`set-*` writes, and README:431 says a
    # config/state disagreement is reported. Only the venue was compared, so a
    # stale journal or article type was silently ignored (F175). One note per
    # disagreeing key; the config file wins in every case.
    for _key, _what, _fix in (("journal", "journal", "set-journal"),
                              ("article_type", "article type", "set-article-type")):
        _mirrored = str(state_cfg.get(_key) or "").strip()
        if not _mirrored:
            continue
        _configured = str(cfg.get(_key) or "").strip()
        if _mirrored.casefold() != _configured.casefold():
            notes.append(f"state.json records {_what} {_mirrored!r} but "
                         f"pipeline_config.json selects {_configured!r}: the config file "
                         f"wins (`{_fix}` re-mirrors it).")
    return notes, problems

AGENT_PRESETS = {
    "claude": ["claude", "--permission-mode", "bypassPermissions", "--print"],
    # `codex exec -` is only the BASE argv: resolve_agent_cmd() splices the MCP
    # approval overrides of codex_mcp_overrides() in after the subcommand,
    # because an MCP tool call the operator is never asked about is denied
    # outright in a non-interactive session (see MCP_APPROVALS).
    "codex": ["codex", "exec", "-"],
    # The cross-judge conflict audit is a small, bounded task: this preset is
    # the same CLI at the cheapest reasoning effort, for an operator who asks
    # for it by name. It is NOT the backend of any audit the pipeline SCHEDULES
    # any more (2026-12-11): the LLM defect triage runs on the run's own harness
    # and model (`same_backend_cmd`), so one run never depends on a second CLI's
    # login. The legacy `default_conflict_agent_cmd()` helper still returns it.
    "codex-lite": ["codex", "exec", "-s", "workspace-write",
                   "-c", 'model_reasoning_effort="low"', "-"],
    # The DeepSeek Harness CLI (`dsh`): `headless` is its one-shot driver, so a
    # session is non-interactive and the stage ends with the process. The task
    # is read from stdin (`-`, the delivery codex gets; `dsh` also accepts the
    # task as a positional, but PROMPT.md is far too large for argv), and
    # `--json` replaces the printed final message with a newline-delimited
    # event stream whose opening `session` line carries the persisted session
    # id a continuation adopts (`--session-id`, see resume_argv_for). The
    # harness's own home ($DSH_HOME, default ~/.dsh) owns the model, the
    # DEEPSEEK_API_KEY credential and its MCP servers, exactly as the codex
    # profile owns the codex CLI's, so this preset carries no overrides the way
    # the codex one does.
    "dsh": ["dsh", "--profile", "headless", "--json", "-"],
    # Qwen3.8-27B through an OpenAI-compatible vLLM endpoint (the SSH-tunnel
    # route documented in `paper_qwen_agent.py`). The adapter is a thin
    # provider-config layer around the harness the operator already uses:
    # PAPER_QWEN_HARNESS=codex (default), dsh, or claude. It starts the tunnel only when
    # the endpoint is not already reachable, and a `chat` mode is available for
    # text-only jobs. The model's provider/model/base-url are environment
    # settings (PAPER_QWEN_*; see the adapter's docstring), not pipeline
    # config: the endpoint is deployment-specific, never manuscript content.
    # The adapter is its own executable (shebang `#!/usr/bin/env python3`), not
    # `[sys.executable, path]`: `AGENT_PRESET_BINARIES` is then the adapter's
    # name, and a plain `python3 stub_agent.py` passed through --agent-cmd still
    # does not look like a shipped preset (the dsh suite checks that).
    "qwen": [str(Path(__file__).resolve().with_name("paper_qwen_agent.py"))],
    # dots3-note-prev through the Dots API (https://dots.ai/platform/docs).
    # Like the qwen preset, the adapter is a thin provider-config layer around
    # the harness the operator already uses: PAPER_DOTS_HARNESS=codex (default,
    # the platform's documented Responses route) or dsh (a generated
    # llm-pi-ai route), plus a `chat` mode for text-only jobs. The key is
    # DOTS_API_KEY and the endpoint/model are environment settings
    # (PAPER_DOTS_*; see the adapter's docstring), not pipeline config: the
    # platform account is deployment-specific, never manuscript content.
    "dots": [str(Path(__file__).resolve().with_name("paper_dots_agent.py"))],
}
# The backends an operator may select BY NAME (each maps to a shipped argv;
# `manual` is the no-CLI mode) -- one list, so every --agent/--judge-agent
# parser accepts the same set. A custom --agent-cmd/PAPER_AGENT_CMD stays the
# last route and is never named here.
AGENT_CHOICES = ("codex", "claude", "dsh", "qwen", "dots", "manual")
# The CLI each preset launches (`codex`, `claude`, `dsh`). Derived from the
# preset table itself, so the checks that ask "is this the operator's real
# agent CLI, or a test stub / foreign tool?" (see `_looks_like_preset_cmd`) and
# that ask "was this preset's binary not installed?" (see `agent_install_hint`)
# recognise a preset added above without a second list to keep in step.
AGENT_PRESET_BINARIES = frozenset(
    [os.path.basename(str(argv[0])).lower()
     for argv in AGENT_PRESETS.values() if argv]
    # The native-model router is a shipped adapter too, even though it is not a
    # legacy --agent preset: the defect/conflict audit's "is this a real agent
    # backend?" check must not classify it as a foreign tool.
    + ["paper_model_agent.py"])
# Choices for --conflict-agent (the audit is lightweight by default).
CONFLICT_AGENT_CHOICES = ("codex-lite", *AGENT_CHOICES)

# ---------------------------------------------------------------------------
# MODEL / HARNESS SELECTION (3.11.0)
# ---------------------------------------------------------------------------
# `--agent-model` chooses the MODEL; `--agent-harness` chooses the CLI that
# runs it. The old `--agent` NAME is kept as a legacy shortcut and maps to the
# same (harness, model) pair the operator would otherwise spell out (see
# LEGACY_AGENT_PAIRS). The two axes are independent only where the wire
# protocol supports it: the model family fixes which harnesses can reach it.
#
# "latest" model ids were read from the installed harnesses/catalogs on
# 2026-11-10: Codex 0.167.0 knows gpt-6.1-sol / gpt-6.1-terra; the DSH catalog
# ships deepseek-flash, gpt-6.1-sol/terra, claude-opus-5-5 and
# claude-sonnet-5-5; Claude Code 2.1.74 resolves the `opus`/`sonnet` aliases to
# the latest Anthropic models. `qwen38-27b` is the local vLLM checkpoint name
# the qwen adapter already used (qwen3.8-27b); `dots3-note-preview` is the
# operator-facing name for the Dots API model `dots3-note-prev`.
# The model and harness registries are owned by
# ``repos/agent-common/agent_common/model_runtime.py`` and mounted at
# ``agent-common/`` by the git submodule.  The
# pipeline keeps only the operator-facing aliases and legacy shortcuts.
AGENT_MODELS = {
    name: {
        "label": info.get("label") or name,
        "id": info.get("id") or name,
        "family": info.get("family") or "",
        "default_harness": info.get("default_harness") or "dsh",
        "harnesses": tuple(info.get("harnesses") or ()),
        **({"alias": info["alias"]} if info.get("alias") else {}),
    }
    for name, info in _model_runtime.AGENT_MODELS.items()
}
AGENT_MODELS["default"] = {
    "label": "Harness default", "id": "default", "family": "default",
    "default_harness": _model_runtime.DEFAULT_AGENT_HARNESS,
    "harnesses": _model_runtime.AGENT_HARNESS_CHOICES,
}
AGENT_MODEL_CHOICES = tuple(AGENT_MODELS)
AGENT_HARNESSES = {
    name: {
        "label": info.get("label") or name,
        "binary": info.get("binary") or name,
        "default_model": info.get("default_model") or _model_runtime.DEFAULT_AGENT_MODEL,
    }
    for name, info in _model_runtime.AGENT_HARNESSES.items()
}
AGENT_HARNESS_CHOICES = tuple(AGENT_HARNESSES)
DEFAULT_AGENT_MODEL = _model_runtime.DEFAULT_AGENT_MODEL
DEFAULT_AGENT_HARNESS = _model_runtime.DEFAULT_AGENT_HARNESS
# The legacy `--agent` shortcuts keep their old commands (resolve_agent_cmd),
# but these pairs are what the helper records/reports for them. `None` means
# "the operator's CLI config owns the model" (legacy codex/claude).
LEGACY_AGENT_PAIRS = {
    "codex": ("gpt-codex", None),
    "claude": ("claude-code", None),
    "dsh": ("dsh", "deepseek-flash"),
    "qwen": ("gpt-codex", "qwen38-27b"),
    "dots": ("gpt-codex", "dots3-note-preview"),
    "manual": (None, None),
}


def agent_choice(value) -> str:
    """Normalize an operator spelling for the harness option.

    `gpt codex`, `gpt-codex`, `GPT_CODEX` all become `gpt-codex`; the CLI choices
    stay the single lowercase hyphenated spelling.
    """
    return str(value).strip().lower().replace("_", "-").replace(" ", "-")


def agent_model_is_endpoint(value) -> bool:
    """True when --agent-model is an arbitrary OpenAI-compatible endpoint URL."""
    text = str(value or "").strip().lower()
    return text.startswith("http://") or text.startswith("https://")


def agent_model_choice(value):
    """`--agent-model` accepts a known model name OR an http(s) endpoint URL.

    Delegate to the shared runtime so the provider ids the runtime accepts
    (``gpt-6.1-sol``, ``qwen3.8-27b``, ``dots3-note-prev``, ...) are accepted
    here too, and so a malformed endpoint URL is rejected before a session
    starts instead of passing a non-empty host check and crashing later.
    """
    try:
        return _model_runtime.agent_model_choice(value)
    except _model_runtime.ConfigError as exc:
        raise ValueError(str(exc)) from None


def agent_model_label(model: str) -> str:
    """A short label for a model choice (endpoint URLs are not repeated)."""
    return "custom-endpoint" if agent_model_is_endpoint(model) else str(model)


def agent_pair_supported(harness: str, model: str) -> bool:
    """Can `harness` reach `model` over a protocol it speaks?"""
    if agent_model_is_endpoint(model):
        # An arbitrary endpoint is the OpenAI Chat Completions protocol; dsh's
        # llm-pi-ai route is the harness that speaks it directly. Codex can only
        # use a Responses custom provider, and Claude Code only Anthropic
        # Messages, so neither can be guessed from a chat-completions URL.
        return harness == "dsh"
    canonical = _model_runtime.normalize_agent_model(model)
    info = AGENT_MODELS.get(canonical) or {}
    return harness in (info.get("harnesses") or ())


def agent_model_for_harness(harness: str) -> str:
    """The model a harness uses when only the harness was chosen."""
    return (AGENT_HARNESSES.get(harness) or {}).get("default_model", DEFAULT_AGENT_MODEL)


def agent_harness_for_model(model: str) -> str:
    """The harness a model uses when only the model was chosen."""
    if agent_model_is_endpoint(model):
        return "dsh"
    return (AGENT_MODELS.get(model) or {}).get("default_harness", DEFAULT_AGENT_HARNESS)


def agent_selection_label(harness: str, model: str) -> str:
    if harness and model:
        return f"{harness}/{agent_model_label(model)}"
    return harness or (agent_model_label(model) if model else "manual")

MARKER_FILE = "_pipeline_done.json"
SCORES_FILE = "scores.json"
PROMPT_FILE = "PROMPT.md"
PIN_DIRNAME = "pinned"
LOCK_FILE = "_pipeline.lock"
LOGS_DIRNAME = "_logs"
# EVERY attempt is kept, not just the last one. The run record's `postcheck`
# and `last_error` always describe the FINAL attempt (a retry overwrites them),
# so a run that failed twice used to leave the operator with one failure and no
# way back to the first one's diagnostics or artifacts -- the 2026-09-22 root
# showed "attempt 2" failing on the M1b gate while attempt 1's real problems
# (101 OUTLINE rows with no summary) existed only inside attempt 2's PROMPT.md.
# `attempts_log` in state.json is the machine-readable history;
# `runs/<run>_try<N>_failed/` keeps that attempt's own sandbox (renamed before the
# retry builds a fresh one -- deliverables, transcript and a record.json).
# A failed attempt's WHOLE sandbox is renamed to `runs/<run>_try<N>_failed/` before
# the retry builds a fresh one at `runs/<run>/` -- the operator asked for exactly
# that shape, and it keeps everything (deliverables as the postcheck judged them,
# the transcript, the seeded tables, the corpus copies and a record.json) without
# a second copy of the artifacts.
FAILED_SUFFIX_FMT = "_try{n}_failed"
# A pathological retry loop must not grow state.json without bound: the log keeps
# the last N attempts, each with its messages capped. The archived sandbox keeps
# the full evidence, and `prune` reclaims it with the round it belongs to.
ATTEMPTS_LOG_LIMIT = 25
ATTEMPT_MESSAGE_LIMIT = 4000
# EVERY message of an attempt is kept: the operator asked for the complete
# errors/warnings of the first attempt, the first retry, the second retry, ...
# and a capped list is exactly how attempt 1's two other problems disappeared on
# the 2026-09-22 root. The only guard left is a total BYTES cap per attempt (a
# runaway postcheck could otherwise write megabytes into state.json): when it
# triggers, the note says how many messages were left out, and the attempt's
# archived `record.json`, its transcript and the run log still carry them.
ATTEMPT_LIST_BYTES_LIMIT = 512 * 1024

# ---- the INPUT areas, under their canonical (hyphenated) names --------------
#   * `non-revised/` is the root's pristine copy of `--source` -- it reads like
#     a pipeline OUTPUT, but it is the untouched original;
#   * `raw-data/` is the corpus's raw-data directory: figure/table sources, data
#     tables and the analysis snapshot that the author's own build scripts
#     regenerate;
#   * `human-review-feedback/` and `llm-review-feedback/` are the two feedback
#     evidence areas (see HUMAN_FEEDBACK_DIR below).
# The hyphenated names are the ONLY names the pipeline creates. `setup` renames
# a source's legacy underscore spellings (`raw_data/`, `human_review_feedback/`,
# `llm_review_feedback/`) in the new root and prints each rename; every command,
# check, prompt and skill AFTER setup knows only the canonical names. A root
# created before the 2026-12-10 rename is still READ at its old pristine name
# (`pristine_dirname`), never rewritten by a read-only command.
PRISTINE_DIR = "non-revised"
# The pre-2026-12-10 spelling of the root's pristine copy. Resolved for reads
# only (a writing command may migrate it); never created.
PRISTINE_LEGACY_DIR = "non_revised"
PRISTINE_DIRNAMES = (PRISTINE_DIR,)
# Directory names an evidence LINK may resolve through. A root created before
# the 2026-12-10 rename keeps `non_revised/`, and its canonical
# `<root>/<pristine>/<area>` links must still prove containment: the canonical
# name alone made every such link "not canonical" and the walkers skipped it.
PRISTINE_RESOLVE_DIRNAMES = (PRISTINE_DIR, PRISTINE_LEGACY_DIR)
RAW_DATA_DIR = "raw-data"
# Understood ONLY by `setup`, which renames it in the root's pristine copy.
# It is not an accepted spelling anywhere else (no read fallback).
RAW_DATA_SOURCE_LEGACY_DIR = "raw_data"
RAW_DATA_DIRNAMES = (RAW_DATA_DIR,)
# The human editors'/reviewers' feedback of a REAL submission lives in its own
# top-level area, a sibling of raw-data/: it is the authors' INPUT (never
# submitted, never manuscript text), it drives the concern reconciliation and
# the response letter, and a judge may read it to score how well a version
# ADDRESSES the human-raised concerns. Both areas together are the corpus's
# EVIDENCE areas (see is_evidence_rel / the judge-view layout).
HUMAN_FEEDBACK_DIR = "human-review-feedback"
# The 2026-12-10 rename: `human_review_feedback/` -> `human-review-feedback/`.
# `setup` renames it in the new root (like `raw_data/`); a later command refuses
# a tree that still carries it (`legacy_input_area_problems`).
HUMAN_FEEDBACK_LEGACY_DIR = "human_review_feedback"
# A corpus may ALSO carry a machine-generated review of the previous submission
# in its own top-level area (a sibling of human-review-feedback/). It follows
# the SAME evidence contract -- read-only, never submission text, staged into
# the journal feedback/concerns sessions and shown to judges under evidence/ --
# with one semantic difference: its false-positive findings were filtered out
# upstream, so every remaining finding is a real concern the stages must answer
# (never dismissed merely because a model wrote it, and never silently dropped).
LLM_FEEDBACK_DIR = "llm-review-feedback"
LLM_FEEDBACK_LEGACY_DIR = "llm_review_feedback"
REVIEW_FEEDBACK_DIRS = (HUMAN_FEEDBACK_DIR, LLM_FEEDBACK_DIR)
# The underscore spellings `setup` migrates (and later commands refuse).
LEGACY_FEEDBACK_AREA_NAMES = ((HUMAN_FEEDBACK_LEGACY_DIR, HUMAN_FEEDBACK_DIR),
                              (LLM_FEEDBACK_LEGACY_DIR, LLM_FEEDBACK_DIR))
# A corpus may keep the manuscript version the PREVIOUS journal's editors/
# reviewers actually saw inside the feedback area, under this fixed child name.
# It is EVIDENCE, not the current submission: it never feeds feedback discovery,
# sweeps, counts or corpus identity, and the stages may only use it to
# understand what a raised concern refers to and whether the CURRENT base
# already answers it.
ORIGINAL_SUBMISSION_DIRNAME = "original_submission"
EVIDENCE_DIRNAMES = RAW_DATA_DIRNAMES + REVIEW_FEEDBACK_DIRS
# The source-package areas `setup` guarantees: the three evidence areas plus the
# analysis-code and figure-source areas. An absent one is created EMPTY.
SOURCE_AREA_NAMES = EVIDENCE_DIRNAMES + ("code", "figures")
# An evidence area the operator renamed to `<area>.disabled` (or `.off`) is
# INERT: it is not read as evidence or feedback and it is not part of the
# submission either -- the rename is the documented off-switch, so its files
# must never leak into the corpus, a judge view or a published package.
DISABLED_EVIDENCE_SUFFIXES = ("disabled", "off")
# The stable root the judge view uses to expose the evidence areas (their files
# stay anonymized inside it; see _view_layout).
EVIDENCE_VIEW_ROOT = "evidence"


LEGACY_INPUT_AREA_NAMES = (("raw_figs", RAW_DATA_DIR),)


def legacy_input_area_problems(dirp, include_feedback: bool = False) -> list:
    """Legacy input-area spellings are a hard error, never silently resolved.

    The pipeline has ONE name per input area. A tree carrying `raw_figs/` (or,
    with `include_feedback`, `human_review_feedback/` / `llm_review_feedback/`)
    is not read as evidence: the operator renames it once, deliberately. The
    pre-rename spellings `raw_data/`, `human_review_feedback/` and
    `llm_review_feedback/` are migrated by `setup` in the new root, never read
    as aliases afterwards.

    `include_feedback=False` is the `--source` check: setup MIGRATES those two
    areas, so refusing them there would make the migration unreachable.
    """
    out = []
    pairs = LEGACY_INPUT_AREA_NAMES + (LEGACY_FEEDBACK_AREA_NAMES if include_feedback else ())
    for legacy, canonical in pairs:
        if (Path(dirp) / legacy).exists():
            out.append(f"{legacy}/ is the removed legacy spelling of {canonical}/; rename it "
                       f"(this pipeline no longer resolves aliases)")
    # `raw_data/` is a SETUP-ONLY spelling, migrated once while the pristine
    # copy is created. A root that still carries it was NOT migrated (or was
    # created by older code): a later run/retry/decide must refuse it, never
    # repeat the migration on the read-only pristine tree (F10). The pristine
    # directory itself may use the pre-rename name, so resolve it.
    pristine_name = pristine_dirname(dirp)
    nested_legacy = Path(dirp) / pristine_name / RAW_DATA_SOURCE_LEGACY_DIR
    try:
        if nested_legacy.is_dir():
            out.append(f"{pristine_name}/{RAW_DATA_SOURCE_LEGACY_DIR}/ is the setup-only "
                       f"spelling of {pristine_name}/{RAW_DATA_DIR}/; setup migrates it "
                       f"once while building the root, and no later command may repeat "
                       f"that rename on the pristine copy -- rename it once by hand")
    except OSError:
        pass
    return out


def pristine_dirname(dirp: Path) -> str:
    """The name `dirp` uses for its pristine copy of the original submission.

    Canonical `non-revised/`. A root created before the 2026-12-10 rename still
    carries `non_revised/`: every command RESOLVES it there (the pipeline never
    renames a root behind the operator's back, and a read-only command must not
    write at all). New roots always use the canonical name.
    """
    try:
        d = Path(dirp)
        if (d / PRISTINE_DIR).exists() or (d / PRISTINE_DIR).is_symlink():
            return PRISTINE_DIR
        if (d / PRISTINE_LEGACY_DIR).exists() or (d / PRISTINE_LEGACY_DIR).is_symlink():
            return PRISTINE_LEGACY_DIR
    except OSError:
        pass
    return PRISTINE_DIR


def raw_data_dirname(dirp: Path) -> str:
    """The corpus's read-only raw-data directory name (`raw-data/`).

    `setup` renames a legacy source's `raw_data/` in the new root, so every
    later command sees the canonical name only; there is no read fallback.
    """
    return RAW_DATA_DIR


def area_dir(sb: Path, area: str) -> Path:
    """The directory a recorded input-area key names inside a sandbox.

    The key comes from a state record, not from the operator's argv: resolve it
    with `contained_under` so a tampered `../outside` cannot make a read-only
    integrity probe hash (and report on) a tree outside the root.
    """
    return contained_under(sb, area)


def norm_raw_data_name(rel: str) -> str:
    """A corpus-relative path with forward slashes (no legacy-name mapping)."""
    return rel.replace("\\", "/")


def without_raw_data(m: dict) -> dict:
    """A corpus manifest with the READ-ONLY raw-data area left out.

    Used to compare a published winner with its pin: the raw-data area is an
    INPUT (byte-verified against the pristine copy), not content the stage wrote,
    so a normalised copy of it must not read as "the champion changed".

    ONLY raw data leaves this manifest. The feedback areas are also evidence
    inputs, but they are not this function's exclusion: dropping them too made
    an edit to a winner's `human-review-feedback/` or `llm-review-feedback/`
    invisible to `pinned_integrity` (F103). The inert `<raw-data>.disabled`
    spellings stay out with it.
    """
    def _raw_data_only(rel) -> bool:
        norm = str(rel or "").replace("\\", "/")
        if is_raw_data_rel(norm):
            return True
        return (is_disabled_evidence_rel(norm)
                and norm.split("/", 1)[0].startswith(RAW_DATA_DIR))

    files = {k: v for k, v in (m or {}).get("files", {}).items()
             if not _raw_data_only(k)}
    # Preserve the manifest's COVERAGE keys (`unreadable_dirs`, ...): dropping
    # them made a partially walked winner compare equal to its complete pin,
    # and an unreadable subtree disappeared from the integrity comparison (F68).
    out = {k: v for k, v in (m or {}).items() if k not in ("files", "count")}
    out["files"] = files
    out["count"] = len(files)
    return out
