"""
LOMINII Grid Crawler
======================

Query-aware deterministic grid traversal layer.

Architecture
------------

User / AI Query
    ↓
placement.py
    ├── identity/message placement
    ├── room placement
    ├── workspace placement
    └── full-text placement
    ↓
tokenizer.py
    ├── language detection
    ├── tokenization
    ├── linguistic normalization
    ├── alphabet mapping
    └── word coordinates
    ↓
grid_crawler.py
    ├── query entry points
    ├── token entry points
    ├── full-query entry point
    ├── K traversal
    ├── forward movement
    ├── backward perturbation
    └── Elastic Cloud
    ↓
MemoryGrid
    ├── Letter Grid
    ├── Word Grid
    └── Full-text Storage Grid
    ↓
Candidate Board
    ↓
crawler_retrieval.py
    ↓
ranking.py
    ↓
PromptManager
    ↓
AI Model / AI Models
    ↓
Response

Responsibilities
----------------

GridCrawler:

    - receives a user's query
    - tokenizes the query
    - creates deterministic grid entry points
    - uses placement.py where placement context is available
    - uses tokenizer linguistic coordinates
    - enters MemoryGrid through canonical GSP positions
    - traverses K positions
    - applies forward movement
    - applies backward perturbations
    - applies Elastic Cloud
    - collects candidates
    - returns query-aware candidate metadata

GridCrawler does NOT:

    - rank final results
    - decide final intent
    - generate prompts
    - generate answers
    - replace intent_analyzer.py
    - replace placement.py
    - replace tokenizer.py
    - perform AI reasoning

IMPORTANT
---------

K and D belong to crawling.

They do NOT belong to:

    - tokenizer.py
    - letter placement
    - word placement
    - MemoryGrid document placement
    - prompt generation
    - AI model inference

The crawler is a retrieval traversal layer.

It prepares candidate knowledge for the AI.

Canonical crawler configuration:

    K             = 250
    forward_d     = 5
    backward_k    = 5
    backward_d    = 1
"""

from __future__ import annotations

from typing import (
    Any,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
)


# ============================================================================
# KEYBOARD / GSP
# ============================================================================

from lominii_platform.memory.keyboard import (
    gsp_place,
    elastic_cloud,
    calculate_lsum,
    calculate_ssum,
    first_letter_index,
    normalise,
)


# ============================================================================
# TOKENIZER
# ============================================================================

from lominii_platform.alphabets import normalize_lang
from lominii_platform.keymaps.keyboard import tokenize


# ============================================================================
# PLACEMENT
# ============================================================================

try:

    from placement import (
        Placement,
    )

except ImportError:

    Placement = None


# ============================================================================
# CRAWLER CONFIGURATION
# ============================================================================

CRAWLER_K = 250

FORWARD_D = 5

BACKWARD_K = 5

BACKWARD_D = 1

DEFAULT_LIMIT = 250

ELASTIC_RADIUS = 1

ELASTIC_FIRST_LETTER_RADIUS = 1


# ============================================================================
# HELPERS
# ============================================================================

def _normalise_cell(
    row: int,
    col: int,
    rows: int,
    cols: int,
) -> Tuple[int, int]:

    return (
        ((int(row) - 1) % rows) + 1,
        int(col) % cols,
    )


def _candidate_key(
    candidate: Dict[str, Any],
) -> Tuple[Any, Any]:

    return (
        candidate.get(
            "doc_id"
        ),

        candidate.get(
            "original"
        ),
    )


def _document_key(
    candidate: Dict[str, Any],
) -> Any:

    return candidate.get(
        "doc_id"
    )


# ============================================================================
# GRID CRAWLER
# ============================================================================

class GridCrawler:
    """
    Query-aware deterministic crawler.

    The crawler converts a query into multiple independent
    retrieval routes.

    Query routes:

        ROUTE 1
            Full-query GSP entry.

        ROUTE 2
            Individual token GSP entries.

        ROUTE 3
            Tokenizer Word Grid coordinates.

        ROUTE 4
            MemoryGrid Letter Grid coordinates.

        ROUTE 5
            Elastic Cloud around canonical token positions.

    These routes remain independent.

    Candidate merging happens here.

    Final ranking belongs above GridCrawler.
    """

    # ========================================================================
    # INITIALIZATION
    # ========================================================================

    def __init__(
        self,
        memory_grid: Any,
        placement: Optional[Any] = None,
        K: int = CRAWLER_K,
        forward_d: int = FORWARD_D,
        backward_k: int = BACKWARD_K,
        backward_d: int = BACKWARD_D,
        elastic_radius: int = ELASTIC_RADIUS,
        elastic_first_letter_radius: int = (
            ELASTIC_FIRST_LETTER_RADIUS
        ),
    ) -> None:

        self.memory = memory_grid

        self.placement = placement

        self.K = int(
            K
        )

        self.forward_d = int(
            forward_d
        )

        self.backward_k = int(
            backward_k
        )

        self.backward_d = int(
            backward_d
        )

        self.elastic_radius = int(
            elastic_radius
        )

        self.elastic_first_letter_radius = int(
            elastic_first_letter_radius
        )

    # ========================================================================
    # GRID DIMENSIONS
    # ========================================================================

    @property
    def rows(
        self,
    ) -> int:

        return int(
            getattr(
                self.memory,
                "rows",
                64,
            )
        )

    # ------------------------------------------------------------------------

    @property
    def cols(
        self,
    ) -> int:

        return int(
            getattr(
                self.memory,
                "cols",
                1331,  # LOMINII-C-FACE-1331-CONSISTENT
            )
        )

    # ========================================================================
    # QUERY LANGUAGE
    # ========================================================================

    def resolve_language(
        self,
        lang: str = "en",
    ) -> str:
        """
        Normalize the query language.

        Language ownership remains with tokenizer.py.
        """

        return normalize_lang(
            lang
        )

    # ========================================================================
    # QUERY TOKENIZATION
    # ========================================================================

    def tokenize_query(
        self,
        query: str,
        lang: str = "en",
    ) -> List[
        Dict[str, Any]
    ]:
        """
        Tokenize a user query.

        Tokenizer remains the owner of:

            - token boundaries
            - language normalization
            - stems
            - alphabet indices
            - word-grid coordinates
            - local dialect token representation
        """

        if not query:

            return []

        active_language = self.resolve_language(
            lang
        )

        return tokenize(
            query,
            active_language,
        )

    # ========================================================================
    # CANONICAL GSP ENTRY
    # ========================================================================

    
    def _content_place_meta(self, text: str, lang: str = "en") -> Dict[str, Any]:
        """LOMINII-A1: L/S/c/start_row only from content_place_from_name (face chain)."""
        text = str(text or "")
        active = self.resolve_language(lang) if hasattr(self, "resolve_language") else (lang or "en")
        try:
            from lominii_platform.gsp_chain import content_place_from_name
            info = content_place_from_name(text, active) or {}
        except Exception as e:
            raise RuntimeError(
                "crawl entry requires content_place_from_name: %s: %s" % (type(e).__name__, e)
            ) from e
        if info.get("start_row") is None and not info.get("L") and not info.get("S"):
            raise RuntimeError("content_place_from_name returned empty for crawl entry")
        return {
            "normalized": info.get("name") or text,
            "L": int(info.get("L") or 0),
            "S": abs(int(info.get("S") or 0)),
            "c": int(info.get("c") if info.get("c") is not None else (info.get("start_col") or 0)),
            "start_row": int(info.get("start_row") or 0),
            "start_col": int(info.get("c") if info.get("c") is not None else (info.get("start_col") or 0)),
            "uid": info.get("uid") or info.get("uid_str"),
            "source": "content_place_from_name",
            "cells": info.get("cells"),
        }

    
    def canonical_start_row(
        self,
        text: str,
        lang: str = "en",
        uid: Optional[Any] = None,
        placement_type: str = "query",
    ) -> int:
        """
        Resolve canonical GSP start row.

        If placement.py is available and can handle the supplied
        placement type, it may be used as the higher-level placement
        authority.

        Otherwise keyboard.py remains the canonical GSP fallback.

        This preserves the architecture:

            placement.py
                owns contextual placement.

            keyboard.py
                owns GSP mathematics.
        """

        if not text:

            return 0

        active_language = self.resolve_language(
            lang
        )

        # --------------------------------------------------------------------
        # PLACEMENT LAYER
        # --------------------------------------------------------------------

        if self.placement is not None:

            if hasattr(
                self.placement,
                "place",
            ):

                try:

                    result = self.placement.place(
                        text=text,
                        lang=active_language,
                        uid=uid,
                        placement_type=placement_type,
                    )

                    if isinstance(
                        result,
                        dict,
                    ):

                        start_row = result.get(
                            "start_row"
                        )

                        if start_row:

                            return int(
                                start_row
                            )

                except (
                    TypeError,
                    AttributeError,
                    ValueError,
                ):

                    pass

        # --------------------------------------------------------------------
        # CONTENT PLACE (authoritative full uid_chain S)
        # --------------------------------------------------------------------
        meta = self._content_place_meta(text, active_language)
        return int(meta.get("start_row") or 0)

    # ========================================================================
    # QUERY GSP INFORMATION
    # ========================================================================

    def query_gsp(
        self,
        query: str,
        lang: str = "en",
        uid: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Build canonical GSP metadata for a complete query.

        The query is treated as a complete-text retrieval entry.

        This is independent from per-token crawling.
        """

        active_language = self.resolve_language(
            lang
        )

        meta = self._content_place_meta(query, active_language)
        start_row = self.canonical_start_row(
            text=query,
            lang=active_language,
            uid=uid,
            placement_type="query",
        )
        # Prefer content-place L/S/c; start_row still via canonical (placement.py then content)
        if not start_row:
            start_row = meta.get("start_row") or 0

        return {

            "query": query,

            "normalized": meta.get("normalized") or query,

            "lang": meta.get("lang") or active_language,

            "L": int(meta.get("L") or 1),

            "S": int(meta.get("S") or 0),

            "c": int(meta.get("c") or 0),

            "uid": meta.get("uid"),

            "source": meta.get("source"),

            "start_row": int(start_row),

            "rows": self.rows,

            "cols": self.cols,
        }

    # ========================================================================
    # FORWARD POSITION
    # ========================================================================

    def forward_row(
        self,
        start_row: int,
        k: int,
    ) -> int:

        return (
            (
                int(start_row)
                - 1
                + int(k)
                * self.forward_d
            )
            % self.rows
        ) + 1

    # ========================================================================
    # BACKWARD PERTURBATIONS
    # ========================================================================

    def backward_rows(
        self,
        forward_row: int,
    ) -> List[
        int
    ]:

        rows: List[
            int
        ] = []

        for perturbation in range(
            1,
            self.backward_k + 1,
        ):

            row = (
                (
                    int(forward_row)
                    - 1
                    - perturbation
                    * self.backward_d
                )
                % self.rows
            ) + 1

            rows.append(
                row
            )

        return rows

    # ========================================================================
    # TRAVERSAL PATH
    # ========================================================================

    def traversal_path(
        self,
        start_row: int,
        start_col: int,
    ) -> List[
        Dict[str, Any]
    ]:
        """
        Build the deterministic traversal path.

        Every K split contains:

            forward position

            then:

                backward -1
                backward -2
                backward -3
                backward -4
                backward -5
        """

        path: List[
            Dict[str, Any]
        ] = []

        seen: Set[
            Tuple[int, int]
        ] = set()

        for k in range(
            self.K
        ):

            forward = self.forward_row(
                start_row,
                k,
            )

            col = (
                int(start_col)
                + k
            ) % self.cols

            forward_cell = (
                forward,
                col,
            )

            if forward_cell not in seen:

                seen.add(
                    forward_cell
                )

                path.append({

                    "row": forward,

                    "col": col,

                    "k": k,

                    "direction": "forward",

                    "perturbation_k": 0,
                })

            # --------------------------------------------------------------
            # BACKWARD PERTURBATION
            # --------------------------------------------------------------

            for perturbation_k, backward in enumerate(
                self.backward_rows(
                    forward
                ),
                start=1,
            ):

                cell = (
                    backward,
                    col,
                )

                if cell in seen:

                    continue

                seen.add(
                    cell
                )

                path.append({

                    "row": backward,

                    "col": col,

                    "k": k,

                    "direction": "backward",

                    "perturbation_k": perturbation_k,
                })

        return path

    # ========================================================================
    # ELASTIC CLOUD
    # ========================================================================

    def elastic_candidates(
        self,
        L: int,
        S: int,
        c: int,
    ) -> List[
        Dict[str, int]
    ]:

        return elastic_cloud(
            L=L,
            S=S,
            c=c,
            radius=self.elastic_radius,
            first_letter_radius=(
                self.elastic_first_letter_radius
            ),
            C=self.cols,
            R=self.rows,
        )

    # ========================================================================
    # MEMORY CELL ACCESS
    # ========================================================================

    def _read_cell(
        self,
        row: int,
        col: int,
    ) -> List[
        Dict[str, Any]
    ]:
        """
        Read every available MemoryGrid route intersecting
        the crawler position.
        """

        results: List[
            Dict[str, Any]
        ] = []

        # --------------------------------------------------------------------
        # FULL-TEXT STORAGE GRID
        # --------------------------------------------------------------------

        if hasattr(
            self.memory,
            "get_tokens_at_storage",
        ):

            results.extend(
                self.memory.get_tokens_at_storage(
                    row
                )
            )

        # --------------------------------------------------------------------
        # WORD GRID
        # --------------------------------------------------------------------

        if hasattr(
            self.memory,
            "get_tokens_at_word",
        ):

            results.extend(
                self.memory.get_tokens_at_word(
                    row,
                    col,
                )
            )

        # --------------------------------------------------------------------
        # LEGACY
        # --------------------------------------------------------------------

        elif hasattr(
            self.memory,
            "get_tokens_at",
        ):

            results.extend(
                self.memory.get_tokens_at(
                    row,
                    col,
                )
            )

        return results

    # ========================================================================
    # LETTER ROUTE
    # ========================================================================

    def crawl_token_letters(
        self,
        token_info: Dict[str, Any],
    ) -> List[
        Dict[str, Any]
    ]:
        """
        Retrieve candidates directly through the Letter Grid.

        This is important because the AI must not depend only
        on whole-text or whole-word matching.

        Tokenized linguistic information is also a retrieval path.
        """

        results: List[
            Dict[str, Any]
        ] = []

        seen: Set[
            Tuple[Any, Any]
        ] = set()

        if not hasattr(
            self.memory,
            "get_tokens_at_letter",
        ):

            return results

        letters = token_info.get(
            "letter",
            [],
        )

        for letter_index in letters:

            entries = (
                self.memory.get_tokens_at_letter(
                    int(letter_index)
                )
            )

            for entry in entries:

                key = _candidate_key(
                    entry
                )

                if key in seen:

                    continue

                seen.add(
                    key
                )

                result = dict(
                    entry
                )

                result["crawl"] = {

                    "route": "letter",

                    "letter_index": int(
                        letter_index
                    ),
                }

                results.append(
                    result
                )

        return results

    # ========================================================================
    # WORD ROUTE
    # ========================================================================

    def crawl_token_word_grid(
        self,
        token_info: Dict[str, Any],
    ) -> List[
        Dict[str, Any]
    ]:
        """
        Retrieve candidates directly through the tokenizer-defined
        Word Grid coordinate.
        """

        results: List[
            Dict[str, Any]
        ] = []

        if not hasattr(
            self.memory,
            "get_tokens_at_word",
        ):

            return results

        word = token_info.get(
            "word"
        ) or {}

        row = int(
            word.get(
                "row",
                0,
            )
        )

        col = int(
            word.get(
                "col",
                0,
            )
        )

        if row < 0:

            return results

        entries = (
            self.memory.get_tokens_at_word(
                row,
                col,
            )
        )

        seen: Set[
            Tuple[Any, Any]
        ] = set()

        for entry in entries:

            key = _candidate_key(
                entry
            )

            if key in seen:

                continue

            seen.add(
                key
            )

            result = dict(
                entry
            )

            result["crawl"] = {

                "route": "word_grid",

                "row": row,

                "col": col,
            }

            results.append(
                result
            )

        return results

    # ========================================================================
    # CRAWL ONE CELL
    # ========================================================================

    def crawl_cell(
        self,
        row: int,
        col: int,
    ) -> List[
        Dict[str, Any]
    ]:

        row, col = _normalise_cell(
            row,
            col,
            self.rows,
            self.cols,
        )

        return self._read_cell(
            row,
            col,
        )

    # ========================================================================
    # MAIN GRID CRAWL
    # ========================================================================

    def crawl(
        self,
        start_row: int,
        start_col: int,
        L: Optional[int] = None,
        S: Optional[int] = None,
        c: Optional[int] = None,
        limit: int = DEFAULT_LIMIT,
    ) -> List[
        Dict[str, Any]
    ]:
        """
        Deterministic grid traversal.

        Order:

            canonical path
                ↓
            backward perturbations
                ↓
            Elastic Cloud
                ↓
            candidate collection
        """

        candidates: List[
            Dict[str, Any]
        ] = []

        seen_candidates: Set[
            Tuple[Any, Any]
        ] = set()

        path = self.traversal_path(
            start_row,
            start_col,
        )

        for position in path:

            row = position[
                "row"
            ]

            col = position[
                "col"
            ]

            cells = [{

                "row": row,

                "col": col,

                "source": position[
                    "direction"
                ],

                "k": position[
                    "k"
                ],

                "perturbation_k": position[
                    "perturbation_k"
                ],
            }]

            # --------------------------------------------------------------
            # ELASTIC CLOUD
            # --------------------------------------------------------------

            if (
                L is not None
                and S is not None
                and c is not None
            ):

                elastic = self.elastic_candidates(
                    L=L,
                    S=S,
                    c=c,
                )

                for cloud_cell in elastic:

                    cells.append({

                        "row": cloud_cell[
                            "row"
                        ],

                        "col": cloud_cell[
                            "col"
                        ],

                        "source": "elastic",

                        "k": position[
                            "k"
                        ],

                        "perturbation_k": position[
                            "perturbation_k"
                        ],
                    })

            # --------------------------------------------------------------
            # READ
            # --------------------------------------------------------------

            seen_cells: Set[
                Tuple[int, int]
            ] = set()

            for cell in cells:

                cell_key = (

                    int(
                        cell[
                            "row"
                        ]
                    ),

                    int(
                        cell[
                            "col"
                        ]
                    ),
                )

                if cell_key in seen_cells:

                    continue

                seen_cells.add(
                    cell_key
                )

                entries = self.crawl_cell(
                    cell[
                        "row"
                    ],

                    cell[
                        "col"
                    ],
                )

                for entry in entries:

                    key = _candidate_key(
                        entry
                    )

                    if key in seen_candidates:

                        continue

                    seen_candidates.add(
                        key
                    )

                    result = dict(
                        entry
                    )

                    result["crawl"] = {

                        "route": "traversal",

                        "row": cell[
                            "row"
                        ],

                        "col": cell[
                            "col"
                        ],

                        "source": cell[
                            "source"
                        ],

                        "k": cell[
                            "k"
                        ],

                        "perturbation_k": cell[
                            "perturbation_k"
                        ],
                    }

                    candidates.append(
                        result
                    )

                    if len(
                        candidates
                    ) >= limit:

                        return candidates

        return candidates

    # ========================================================================
    # TOKEN GSP INFORMATION
    # ========================================================================

    def token_gsp(
        self,
        token_info: Dict[str, Any],
    ) -> Dict[
        str,
        Any
    ]:
        """
        Resolve GSP information for one linguistic token.
        """

        original = token_info.get(
            "original",
            ""
        )

        lang = token_info.get(
            "lang",
            "en"
        )

        meta = self._content_place_meta(original, lang)
        start_row = self.canonical_start_row(
            text=original,
            lang=lang,
            placement_type="token",
        )
        if not start_row:
            start_row = meta.get("start_row") or 0

        return {

            "text": original,

            "normalized": meta.get("normalized") or original,

            "lang": meta.get("lang") or lang,

            "L": int(meta.get("L") or 1),

            "S": int(meta.get("S") or 0),

            "c": int(meta.get("c") or 0),

            "uid": meta.get("uid"),

            "source": meta.get("source"),

            "start_row": int(start_row),
        }

    # ========================================================================
    # TOKEN CRAWL
    # ========================================================================

    def crawl_token(
        self,
        token_info: Dict[str, Any],
        limit: int = DEFAULT_LIMIT,
    ) -> Dict[
        str,
        Any
    ]:
        """
        Crawl all independent retrieval routes for one token.

        Routes:

            letter
            word_grid
            traversal
        """

        gsp = self.token_gsp(
            token_info
        )

        letter_candidates = (
            self.crawl_token_letters(
                token_info
            )
        )

        word_candidates = (
            self.crawl_token_word_grid(
                token_info
            )
        )

        traversal_candidates = self.crawl(
            start_row=gsp[
                "start_row"
            ],

            start_col=gsp[
                "c"
            ],

            L=gsp[
                "L"
            ],

            S=gsp[
                "S"
            ],

            c=gsp[
                "c"
            ],

            limit=limit,
        )

        return {

            "token": token_info,

            "gsp": gsp,

            "letter": letter_candidates,

            "word_grid": word_candidates,

            "traversal": traversal_candidates,
        }

    # ========================================================================
    # COMPLETE USER QUERY CRAWL
    # ========================================================================

    def crawl_query(
        self,
        query: str,
        lang: str = "en",
        uid: Optional[Any] = None,
        workspace_id: str = "",
        room_id: str = "",
        limit: int = DEFAULT_LIMIT,
    ) -> Dict[
        str,
        Any
    ]:
        """
        Main AI query entry.

        The complete query and individual tokens are both processed.

        This preserves the architecture that the AI can understand:

            whole text

        while also understanding:

            individual words
            linguistic tokens
            alphabet relationships
            word-grid relationships
            GSP storage relationships

        The crawler does not decide which candidate is correct.

        It returns the candidate board for:

            crawler_retrieval.py
            ranking.py
            word_understanding.py
            intent_analyzer.py
            AI models
        """

        active_language = self.resolve_language(
            lang
        )

        tokens = self.tokenize_query(
            query,
            active_language,
        )

        query_gsp = self.query_gsp(
            query=query,
            lang=active_language,
            uid=uid,
        )

        result: Dict[
            str,
            Any
        ] = {

            "query": query,

            "lang": active_language,

            "workspace_id": workspace_id,

            "room_id": room_id,

            "query_gsp": query_gsp,

            "tokens": tokens,

            "token_routes": [],

            "full_query": [],

            "candidates": [],
        }

        # --------------------------------------------------------------------
        # FULL QUERY ROUTE
        #
        # The complete query enters the GSP traversal independently.
        # --------------------------------------------------------------------

        full_query_candidates = self.crawl(

            start_row=query_gsp[
                "start_row"
            ],

            start_col=query_gsp[
                "c"
            ],

            L=query_gsp[
                "L"
            ],

            S=query_gsp[
                "S"
            ],

            c=query_gsp[
                "c"
            ],

            limit=limit,
        )

        result[
            "full_query"
        ] = full_query_candidates

        # --------------------------------------------------------------------
        # TOKEN ROUTES
        # --------------------------------------------------------------------

        for token_info in tokens:

            token_result = self.crawl_token(
                token_info,
                limit=limit,
            )

            result[
                "token_routes"
            ].append(
                token_result
            )

        # --------------------------------------------------------------------
        # UNIFIED CANDIDATE BOARD
        #
        # No ranking.
        #
        # Deduplication only.
        # --------------------------------------------------------------------

        unified: List[
            Dict[str, Any]
        ] = []

        seen_documents: Set[
            Any
        ] = set()

        def add_candidate(
            candidate: Dict[str, Any],
        ) -> None:

            doc_id = _document_key(
                candidate
            )

            if doc_id is None:

                key = _candidate_key(
                    candidate
                )

            else:

                key = doc_id

            if key in seen_documents:

                return

            seen_documents.add(
                key
            )

            unified.append(
                candidate
            )

        # Full query first.
        for candidate in full_query_candidates:

            add_candidate(
                candidate
            )

            if len(
                unified
            ) >= limit:

                break

        # Then token routes.
        if len(
            unified
        ) < limit:

            for token_result in result[
                "token_routes"
            ]:

                for route_name in (

                    "letter",

                    "word_grid",

                    "traversal",
                ):

                    for candidate in token_result[
                        route_name
                    ]:

                        add_candidate(
                            candidate
                        )

                        if len(
                            unified
                        ) >= limit:

                            break

                    if len(
                        unified
                    ) >= limit:

                        break

                if len(
                    unified
                ) >= limit:

                    break

        result[
            "candidates"
        ] = unified[
            :limit
        ]

        return result

    # ========================================================================
    # EXTERNAL CANDIDATE INDEXING
    # ========================================================================

    def index_crawled_candidate(
        self,
        text: str,
        lang: str = "en",
        source: str = "crawler",
    ) -> Optional[
        int
    ]:
        """
        Add newly crawled external knowledge into MemoryGrid.

        The external crawler may discover information.

        GridCrawler indexes it.

        MemoryGrid owns the actual storage routes.
        """

        if not text:

            return None

        if not hasattr(
            self.memory,
            "add_document",
        ):

            return None

        return self.memory.add_document(
            text=text,
            lang=lang,
            source=source,
        )

    # ========================================================================
    # INDEX MANY
    # ========================================================================

    def index_crawled_candidates(
        self,
        candidates: List[
            Dict[str, Any]
        ],
        lang: str = "en",
        source: str = "crawler",
    ) -> List[
        int
    ]:

        document_ids: List[
            int
        ] = []

        for candidate in candidates:

            text = (

                candidate.get(
                    "text"
                )

                or candidate.get(
                    "content"
                )

                or candidate.get(
                    "body"
                )
            )

            if not text:

                continue

            candidate_lang = (

                candidate.get(
                    "lang"
                )

                or lang
            )

            candidate_source = (

                candidate.get(
                    "source"
                )

                or source
            )

            doc_id = self.index_crawled_candidate(

                text=text,

                lang=candidate_lang,

                source=candidate_source,
            )

            if doc_id is not None:

                document_ids.append(
                    doc_id
                )

        return document_ids


# ============================================================================
# FUNCTIONAL API
# ============================================================================

def crawl(
    memory_grid: Any,
    start_row: int,
    start_col: int,
    limit: int = DEFAULT_LIMIT,
    L: Optional[int] = None,
    S: Optional[int] = None,
    c: Optional[int] = None,
    placement: Optional[Any] = None,
) -> List[
    Dict[str, Any]
]:

    crawler = GridCrawler(
        memory_grid=memory_grid,
        placement=placement,
    )

    return crawler.crawl(

        start_row=start_row,

        start_col=start_col,

        L=L,

        S=S,

        c=c,

        limit=limit,
    )


# ----------------------------------------------------------------------------

def crawl_query(
    memory_grid: Any,
    query: str,
    lang: str = "en",
    uid: Optional[Any] = None,
    workspace_id: str = "",
    room_id: str = "",
    limit: int = DEFAULT_LIMIT,
    placement: Optional[Any] = None,
) -> Dict[
    str,
    Any
]:
    """
    Main functional API for AI query retrieval.
    """

    crawler = GridCrawler(
        memory_grid=memory_grid,
        placement=placement,
    )

    return crawler.crawl_query(

        query=query,

        lang=lang,

        uid=uid,

        workspace_id=workspace_id,

        room_id=room_id,

        limit=limit,
    )


# ============================================================================
# CONFIGURATION
# ============================================================================

def crawler_config(
) -> Dict[
    str,
    int
]:

    return {

        "K": CRAWLER_K,

        "forward_d": FORWARD_D,

        "backward_k": BACKWARD_K,

        "backward_d": BACKWARD_D,

        "elastic_radius": ELASTIC_RADIUS,

        "elastic_first_letter_radius":
            ELASTIC_FIRST_LETTER_RADIUS,
    }


# ============================================================================
# DEVELOPMENT TEST
# ============================================================================

if __name__ == "__main__":

    print(
        "LOMINII Query-Aware Grid Crawler"
    )

    print(
        crawler_config()
    )