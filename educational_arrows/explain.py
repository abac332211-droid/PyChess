"""Evidence-based Arabic explanations for PyChess move analysis.

This module deliberately avoids generic strategic claims. It only states tactical
facts that can be checked by replaying legal moves from the supplied position.
"""
from __future__ import annotations

from pychess_engine.position import Position, clone_position, move_to_uci, uci_to_move


PIECE_NAMES = {
    "P": "البيدق", "N": "الحصان", "B": "الفيل",
    "R": "القلعة", "Q": "الوزير", "K": "الملك",
    "p": "البيدق", "n": "الحصان", "b": "الفيل",
    "r": "القلعة", "q": "الوزير", "k": "الملك",
}
PIECE_VALUES = {"P": 1, "N": 3, "B": 3, "R": 5, "Q": 9, "K": 100}


def square_name(index: int) -> str:
    """Convert a 0..63 board index to algebraic coordinates."""
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < 64:
        raise ValueError("Invalid board square")
    return chr(ord("a") + index % 8) + str(8 - index // 8)


def _position_with_turn(position: Position, turn: str) -> Position:
    """Clone a board with a requested side to move for threat inspection.

    strict_fen=False is intentional: this is a tactical probe of the hypothetical
    opponent turn, not a claim that the original side has already moved.
    """
    if turn not in ("w", "b"):
        raise ValueError("Invalid side to move")
    if turn == position.turn:
        return clone_position(position)
    fields = position.to_fen().split()
    if turn != position.turn:
        # En-passant belongs only to the side currently to move. A hypothetical
        # opponent-turn probe happens after this player has moved, so that right
        # will have expired and must not be carried into the probe.
        fields[3] = "-"
    fields[1] = turn
    return Position(" ".join(fields), strict_fen=False)


def _capture_profiles(position: Position, attacker_turn: str) -> dict[str, list[dict]]:
    """List legal captures and whether the captured piece can be recaptured.

    En-passant is attributed to the captured pawn's square, while recaptures are
    checked on the capturing pawn's landing square. Kings are never material targets.
    """
    cursor = _position_with_turn(position, attacker_turn)
    if cursor.automatic_draw_status() is not None:
        return {}
    profiles: dict[str, list[dict]] = {}
    attacker_is_white = attacker_turn == "w"

    for move in cursor.legal_moves():
        frm, to, _promotion = move
        victim_square = to
        victim = cursor.board[victim_square]

        # En-passant captures land on an empty target square. Attribute the
        # attack to the pawn's actual square, while checking recaptures on the
        # attacker's landing square after the move.
        if (
            victim == "."
            and cursor.board[frm].upper() == "P"
            and cursor.ep == to
        ):
            victim_square = to + (8 if attacker_is_white else -8)
            if not 0 <= victim_square < 64:
                continue
            victim = cursor.board[victim_square]

        if victim == "." or victim.upper() == "K":
            continue
        if victim.isupper() == attacker_is_white:
            continue

        attacker = cursor.board[frm]
        undo = cursor.make_move(move)
        try:
            # A legal reply after an automatic game-ending draw is not a
            # playable recapture in the game being explained.
            recaptures = [] if cursor.automatic_draw_status() is not None else [
                reply for reply in cursor.legal_moves()
                if reply[1] == to
            ]
        finally:
            cursor.unmake_move(move, undo)

        profiles.setdefault(square_name(victim_square), []).append({
            "victim": victim,
            "attacker": attacker,
            "capture": move_to_uci(move),
            "recapturable": bool(recaptures),
        })
    return profiles


def _protection_reasons(position: Position, move: tuple, after: Position) -> list[dict]:
    """Explain only pieces that change from freely capturable to defended/safe."""
    if (
        position.automatic_draw_status() is not None
        or after.automatic_draw_status() is not None
    ):
        # Once the game has ended, threats/recaptures cannot justify a tactical
        # claim that a piece was saved or defended by the move.
        return []
    if after.in_check():
        # Legal enemy replies are restricted to answering the check. An absent
        # capture during that forced reply does not prove another threat gone.
        return []
    # If the moving side starts in check, hypothetical enemy captures before
    # the move are not meaningful; the move must first answer that check.
    if position.in_check():
        return []

    enemy_turn = "b" if position.turn == "w" else "w"
    before = _capture_profiles(position, enemy_turn)
    after_profiles = _capture_profiles(after, after.turn)

    frm, to, promotion = move
    moving_piece = position.board[frm]
    castling_rook = None
    if moving_piece.upper() == "K" and abs(to - frm) == 2:
        rank_start = 56 if moving_piece.isupper() else 0
        if to > frm:
            castling_rook = (rank_start + 7, rank_start + 5)
        else:
            castling_rook = (rank_start, rank_start + 3)

    reasons = []
    seen = set()

    for origin, piece in enumerate(position.board):
        if piece == "." or piece.upper() == "K":
            continue
        if piece.isupper() != (position.turn == "w"):
            continue

        origin_square = square_name(origin)
        before_options = before.get(origin_square, [])
        if not before_options or not any(not option["recapturable"] for option in before_options):
            continue

        # Follow the selected piece, including its promoted identity, and the
        # rook that changes squares during castling. Other friendly pieces
        # remain on their original squares.
        expected_piece = piece
        is_moved_piece = origin == frm or (
            castling_rook is not None and origin == castling_rook[0]
        )
        if origin == frm:
            result_square = square_name(to)
            if promotion:
                expected_piece = promotion
        elif castling_rook is not None and origin == castling_rook[0]:
            result_square = square_name(castling_rook[1])
        else:
            result_square = origin_square

        result_index = (8 - int(result_square[1])) * 8 + ord(result_square[0]) - ord("a")
        if after.board[result_index] != expected_piece:
            continue
        if result_square in seen:
            continue

        after_options = after_profiles.get(result_square, [])
        if any(not option["recapturable"] for option in after_options):
            continue

        name = PIECE_NAMES[expected_piece]
        if origin == frm and promotion:
            lead = (
                f"تُبعد القطعة الناتجة عن ترقية البيدق إلى {name} عن أخذ مباشر "
                f"كان متاحاً للخصم من دون رد قانوني مباشر؛ "
                f"ظهرت على {result_square} بعد الترقية."
            )
        elif castling_rook is not None and origin == castling_rook[0]:
            lead = (
                f"تُبعد {name} عن أخذ مباشر كان متاحاً للخصم من دون رد قانوني مباشر؛ "
                f"نُقلت بالتبييت من {origin_square} إلى {result_square}."
            )
        elif origin == frm:
            lead = (
                f"تُبعد {name} عن أخذ مباشر كان متاحاً للخصم من دون رد قانوني مباشر؛ "
                f"نُقلت من {origin_square} إلى {result_square}."
            )
        elif not after_options:
            lead = (
                f"تزيل النقلة تهديد أخذ مباشر كان يستهدف {name} على المربع {result_square}."
            )
        else:
            lead = (
                f"تجعل الأخذ المباشر على {name} في المربع {result_square} قابلاً لرد قانوني مباشر."
            )

        if not after_options:
            detail = (
                "بعد النقلة لا توجد نقلة أخذ قانونية مباشرة تستهدف هذه القطعة في الوضعية الناتجة."
            )
        else:
            detail = (
                "إذا أخذها الخصم، يوجد رد قانوني مباشر يتيح أخذ القطعة المهاجمة في الرد المباشر؛ "
                "لكن وجود هذا الرد وحده لا يثبت أن التبادل رابح أو أن القطعة آمنة بعد بقية الردود."
            )

        reasons.append({
            "code": "piece_saved" if is_moved_piece else "piece_defended",
            "text": lead + " " + detail,
            "piece": expected_piece,
            "square": result_square,
        })
        seen.add(result_square)

    # Prefer the most valuable rescued piece, then keep the explanation concise.
    reasons.sort(
        key=lambda item: PIECE_VALUES.get(item["piece"].upper(), 0),
        reverse=True,
    )
    return reasons[:3]


def _move_description(position: Position, move: tuple) -> tuple[str, bool, bool]:
    """Return an Arabic move description plus check/mate flags."""
    frm, to, promotion = move
    moving = position.board[frm]
    captured = position.board[to]
    capture_square = to
    is_en_passant = (
        moving.upper() == "P" and to == position.ep and captured == "."
    )
    if is_en_passant:
        # The pawn lands on the en-passant target, but the captured pawn
        # remains on the adjacent square until this move removes it.
        capture_square = to + (8 if moving.isupper() else -8)
        captured = position.board[capture_square]

    side = "الأبيض" if position.turn == "w" else "الأسود"
    piece_name = PIECE_NAMES[moving]
    from_square, to_square = square_name(frm), square_name(to)

    if captured != ".":
        if is_en_passant:
            action = (
                f"يأخذ {PIECE_NAMES[captured]} بالتجاوز من "
                f"{square_name(capture_square)} إلى {to_square}"
            )
        else:
            action = f"يأخذ {PIECE_NAMES[captured]} على {to_square}"
        if promotion:
            action += f" ويرقّي البيدق إلى {PIECE_NAMES[promotion]}"
    elif promotion:
        action = f"يرقّي البيدق إلى {PIECE_NAMES[promotion]} على {to_square}"
    else:
        action = f"ينقل {piece_name} من {from_square} إلى {to_square}"

    undo = position.make_move(move)
    try:
        gives_check = position.in_check()
        terminal_status = position.automatic_draw_status()
        is_mate = terminal_status == "checkmate"
        is_stalemate = terminal_status == "stalemate"
        automatic_draw = terminal_status in (
            "dead_position", "fivefold_repetition", "seventyfive_moves"
        )
    finally:
        position.unmake_move(move, undo)

    if is_mate:
        action += " ويحقق كش مات"
    elif gives_check:
        action += " مع إعطاء كش"
    if is_stalemate:
        action += " ويؤدي إلى جمود"
    elif automatic_draw:
        draw_text = {
            "dead_position": "تعادل تلقائي لوضعية ميتة بحسب كاشف المحرك",
            "fivefold_repetition": "تعادل تلقائي بالتكرار الخماسي",
            "seventyfive_moves": "تعادل تلقائي بقاعدة الخمس والسبعين نقلة",
        }[terminal_status]
        action += " ويؤدي إلى " + draw_text
    return f"{side}: {action}.", gives_check, is_mate


def _describe_pv(position: Position, pv: list[str], max_plies: int = 6) -> str | None:
    """Translate a fully legal, sequential principal variation into Arabic."""
    if not isinstance(pv, list) or not pv or any(not isinstance(token, str) for token in pv):
        return None
    cursor = clone_position(position)
    descriptions = []
    for index, token in enumerate(pv):
        if cursor.automatic_draw_status() is not None:
            # The game has ended; later legal-looking moves are not part of its PV.
            return None
        move = uci_to_move(cursor, token)
        if move is None:
            # Never publish a plausible prefix of a PV whose later move is illegal.
            return None
        if index < max_plies:
            description, _check, _mate = _move_description(cursor, move)
            descriptions.append(description)
        cursor.make_move(move)
    if not descriptions:
        return None
    return "في الخط الرئيسي الذي أعاده المحرك: " + " ثم ".join(descriptions)


def build_move_explanation(
    position: Position,
    move: tuple,
    pv: list[str] | None = None,
    score: dict | None = None,
    depth: int = 0,
) -> dict:
    """Build concise, evidence-linked Arabic explanations for one legal move."""
    if position.automatic_draw_status() is not None:
        raise ValueError("Cannot explain a move from an automatically finished position")
    if not isinstance(move, tuple) or move not in position.legal_moves():
        raise ValueError("Explanation requires a legal move in the supplied position")
    cursor = clone_position(position)
    move_uci = move_to_uci(move)
    description, gives_check, is_mate = _move_description(cursor, move)
    after = clone_position(position)
    after.make_move(move)

    reasons: list[dict] = []
    terminal_status = after.automatic_draw_status()
    if is_mate:
        reasons.append({
            "code": "checkmate",
            "text": "هذه النقلة تنهي المباراة بكش مات؛ لا يملك الخصم أي رد قانوني.",
        })
    elif gives_check:
        reasons.append({
            "code": "check",
            "text": "تعطي هذه النقلة كش؛ ويجب على الخصم إزالة الكش بنقلة قانونية قبل أي متابعة.",
        })
    if terminal_status == "stalemate":
        reasons.append({
            "code": "stalemate",
            "text": "تؤدي هذه النقلة إلى جمود؛ لا يوجد كش، ولا يملك الطرف التالي أي نقلة قانونية.",
        })
    elif terminal_status in ("dead_position", "fivefold_repetition", "seventyfive_moves"):
        draw_reasons = {
            "dead_position": "تنهي هذه النقلة المباراة بتعادل تلقائي؛ صنّف المحرك الوضعية على أنها ميتة.",
            "fivefold_repetition": "تنهي هذه النقلة المباراة بالتعادل التلقائي بسبب التكرار الخماسي.",
            "seventyfive_moves": "تنهي هذه النقلة المباراة بالتعادل التلقائي وفق قاعدة الخمس والسبعين نقلة.",
        }
        reasons.append({"code": "automatic_draw", "text": draw_reasons[terminal_status]})

    frm, to, promotion = move
    moving_piece = position.board[frm]
    captured = position.board[to]
    capture_square = to
    is_en_passant = (
        moving_piece.upper() == "P" and to == position.ep and captured == "."
    )
    if is_en_passant:
        capture_square = to + (8 if moving_piece.isupper() else -8)
        captured = position.board[capture_square]

    if captured != ".":
        if is_en_passant:
            capture_text = (
                f"تلتقط {PIECE_NAMES[captured]} بالتجاوز من المربع "
                f"{square_name(capture_square)}، وتهبط على المربع {square_name(to)}."
            )
        else:
            capture_text = (
                f"تلتقط {PIECE_NAMES[captured]} مباشرة على {square_name(to)}."
            )
        reasons.append({"code": "capture", "text": capture_text})
    if promotion:
        reasons.append({
            "code": "promotion",
            "text": f"ترقّي البيدق إلى {PIECE_NAMES[promotion]}؛ فتتحول قيمته وحركته إلى قطعة أقوى.",
        })
    if position.board[frm].upper() == "K" and abs(to - frm) == 2:
        reasons.append({
            "code": "castling",
            "text": "تنفّذ التبييت: تنقل الملك وتُخرج القلعة من زاوية الرقعة في النقلة نفسها.",
        })

    reasons.extend(_protection_reasons(position, move, after))

    score_warning = None
    if isinstance(score, dict) and score.get("kind") == "mate":
        value = score.get("value")
        if isinstance(value, int) and not isinstance(value, bool):
            if value == 0:
                score_warning = (
                    "نتيجة المات = 0 ملتبسة وغير حاسمة في هذا السياق؛ لم نستخدمها لتحديد "
                    "الفائز أو لتفسير النقلة."
                )
            elif value > 0:
                text = (
                    f"يشير تقييم البحث الحالي إلى مات لصالح صاحب الدور خلال "
                    f"{value} نقلة، عند عمق {depth}."
                )
            elif value < 0:
                text = (
                    f"رغم أن هذه أفضل نقلة أعادها البحث، ما زال التقييم يشير إلى "
                    f"مات ضد صاحب الدور خلال {abs(value)} نقلة، عند عمق {depth}."
                )
            else:
                text = "يشير تقييم البحث الحالي إلى مات ضد صاحب الدور في الوضعية الناتجة."
            if value != 0:
                reasons.append({"code": "mate_evaluation", "text": text})

    if not reasons:
        fallback = (
            "لم تكشف الحسابات التكتيكية المباشرة عن سبب محدد يمكن الجزم به. "
            "اختيار المحرك هنا مبني على تقييم الوضعية والخط الرئيسي، "
            "ولا يصح اختراع مبرر استراتيجي غير مثبت."
        )
    else:
        fallback = None

    validated_pv = (
        pv if isinstance(pv, list) and pv and pv[0] == move_uci else []
    )
    line = _describe_pv(position, validated_pv)
    if line is None:
        note = (
            "لم يتوفر خط رئيسي موثوق من المحرك؛ يقتصر الشرح على الوقائع التي تحققنا منها."
        )
    elif depth:
        note = (
            f"هذا شرح لنتيجة البحث عند عمق {depth}؛ الخط الرئيسي توقعٌ من المحرك "
            "وليس ضمانًا أن الخصم سيلعبه، وقد يتغير الحكم بزيادة عمق البحث."
        )
    else:
        note = "الخط الرئيسي توقعٌ من المحرك، وليس ضمانًا أن الخصم سيلعبه."

    return {
        "move": move_uci,
        "description": description,
        "summary": (
            "أسباب الشرح مستخرجة من النقلات القانونية والوقائع المحسوبة في هذه الوضعية."
        ),
        "reasons": reasons,
        "fallback": fallback,
        "scoreWarning": score_warning,
        "line": line,
        "note": note,
    }
