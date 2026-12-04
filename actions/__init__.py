"""SettleNL custom actions.

Rasa imports every module in this package and registers each `Action` subclass it finds.

Layout (lower layers never import higher ones):
    nlp        text normalisation, fuzzy matching, gibberish / off-topic word lists
    knowledge  glossary, countries and municipalities, plus parsers built on them
    classify   regex intent cues (scam, violence, payment questions, greetings, ...)
    content    every long user-facing text and the builders that assemble answers
    state      reading the tracker, answer validation (attempts / answer_valid), conversation memory
    router     the deterministic free-text router used whenever the LLM punts
    general, fallbacks, terms, letters, taxes, permit, move, housing, dialogue
               the actions, one module per flow or pattern
"""

from .classify import *  # noqa: F401,F403
from .content import *  # noqa: F401,F403
from .dialogue import *  # noqa: F401,F403
from .fallbacks import *  # noqa: F401,F403
from .general import *  # noqa: F401,F403
from .housing import *  # noqa: F401,F403
from .knowledge import *  # noqa: F401,F403
from .letters import *  # noqa: F401,F403
from .move import *  # noqa: F401,F403
from .nlp import *  # noqa: F401,F403
from .permit import *  # noqa: F401,F403
from .router import *  # noqa: F401,F403
from .state import *
from .taxes import *  # noqa: F401,F403
from .terms import *  # noqa: F401,F403
