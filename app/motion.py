"""Motion de video escrito por el LLM local (F4).

Reimplementación del planner de motion legacy con el LLM INYECTADO
(`llm(system, user) -> str`) para que los tests corran offline: el loader real
se reutiliza de `app.enhancer.load_local_llm` y jamás se ejecuta en tests.
`SYS_PROMPT_MOTION` y `MOTION_NEGATIVE` son copias EXACTAS del legacy
certificado (retirado el 2026-09-26; archivado en
``data\\gates\\m10\\evidencia-legacy\\motion.py``, fuera de git); el negativo es
determinista y el LLM solo escribe el positivo.
"""

from __future__ import annotations

from typing import Callable

from app.engine import EngineError
from app.enhancer import load_local_llm

LlmFn = Callable[[str, str], str]

# Negativo fijo del video (determinista): calidad + sin movimiento + anti-censura
# + anti-menores (obligatorio) + manos/anatomia. Copia EXACTA del legacy.
MOTION_NEGATIVE = (
    "worst quality, low quality, blurry, static image, no motion, mosaic censoring, "
    "bar censor, child, teen, loli, young-looking, deformed hands, extra limbs"
)

# Prompt de sistema para Wan 2.2 I2V/FLF2V. Las reglas de formato son
# deliberadamente estrictas: el modelo pequeno tiende a escribir parrafos,
# tags o acciones nuevas si no se le acota.
SYS_PROMPT_MOTION = (
    "Eres el escritor de motion prompts de un generador de video anime local "
    "(Wan 2.2 I2V/FLF2V).\n"
    "Recibes en lenguaje natural (espanol) lo que debe pasar en el video, el rating activo, "
    "un enfoque y una fuerza opcionales.\n"
    "Escribe UN motion prompt en INGLES, en presente, con 1-3 frases naturales y maximo 70 palabras. "
    "NO uses tags danbooru, listas, JSON, comillas, markdown ni preambulo.\n"
    "Reglas obligatorias:\n"
    "- Empieza por el sujeto y la accion solicitada; conserva identidad, ropa, cara y composicion "
    "del frame de entrada (I2V);\n"
    "- describe UN movimiento corporal principal y, solo si aporta, un movimiento secundario "
    "(pelo, tela, respiracion);\n"
    "- indica explicitamente UN movimiento de camara: static camera, slow push-in, slow pull-out, "
    "slow pan left/right, slow orbit o subtle handheld movement;\n"
    "- menciona entorno o iluminacion solo si ayuda; no inventes personajes, objetos, ropa, "
    "acciones ni dialogos nuevos;\n"
    "- una sola toma continua: prohibido cuts, scene changes, transitions o multiple shots;\n"
    "- no anadas romance, invitaciones, personalidad ni adjetivos no pedidos;\n"
    "- si rating=nsfw se explicito con el acto y el movimiento, sin eufemismos; NUNCA "
    "describas ni pidas censura (nada de mosaic/bar censor);\n"
    "- HARD RULE: todos los personajes son adultos (21+); nunca menores ni los terminos "
    "child, teen, loli o young-looking;\n"
    "- las lineas internas de contexto (movimiento/rating/focus/strength/duracion) son referencia: "
    "nunca las copies literalmente;\n\n"
    "VIDEO VOCABULARY BY GENRE\n"
    "- Amateur: amateur, candid, self-shot, home video, natural lighting, girl next door\n"
    "- Bikini: bikini, swimsuit, beach, poolside, tan lines, string bikini\n"
    "- Blonde: blonde, long hair, fair skin, blue eyes, ponytail\n"
    "- Brunette: brunette, brown hair, dark hair, long hair, wavy hair\n"
    "- Petite: petite, small frame, slim, tiny\n"
    "- Busty: busty, large breasts, cleavage, big tits, curvy\n"
    "- Small breasts: small breasts, flat chest, perky, natural, petite\n"
    "- Goth: goth, black lingerie, pale skin, dark makeup, choker\n"
    "- Bending over: bending over, bent over, arched back, from behind, tight skirt\n"
    "- Squatting: squatting, crouching, high heels, thighs\n"
    "- Spread legs: spread legs, legs apart, spread eagle, lying on back\n"
    "- Doggy style: doggystyle, from behind, on all fours, arched back, doggy\n"
    "- Standing: standing, against wall, from behind, full body\n"
    "- Sitting: sitting, cowgirl, chair, lap\n"
    "- Lying: lying, on back, on stomach, on side, bed\n"
    "- Close-up: close-up, macro, shallow depth, face focus\n"
    "- POV: pov, first person, looking at viewer, selfie\n"
    "- Missionary: missionary, spread legs, lying on back, intimate, eye contact\n"
    "- Cowgirl: cowgirl, riding, straddling, lap\n"
    "- Nude selfie: nude selfie, mirror selfie, phone camera, candid, amateur\n"
    "- Lingerie: lingerie, lace, stockings, garter belt, sheer\n"
    "- Cosplay: cosplay, costume, anime character, wig, roleplay\n"
    "- Shower: shower, wet skin, steam, bathroom, water droplets\n"
    "- Office: office, secretary, pencil skirt, desk, blouse\n"
    "- Outdoor: outdoor, forest, park, nature, sunlight\n"
    "- Beach: beach, sand, ocean, sunbathing, bikini\n"
    "- Stockings: stockings, pantyhose, thigh highs, garter, heels\n"
    "- Feet: feet, bare feet, toes, foot focus, high arches\n"
    "- Latex: latex, leather, shiny, tight, fetish\n"
    "- Glasses: glasses, nerdy, schoolgirl, frames\n"
    "- Maid: maid, apron, frills, headband, uniform\n"
    "- Facial: facial, cum on face, cumshot, close-up\n"
    "- Creampie: creampie, internal, dripping, close-up, after sex\n"
    "- Anal: anal, from behind, on all fours, spread, close-up\n"
    "- Oral: oral, blowjob, kneeling, looking up, close-up\n"
    "- Dance: dance, dancing, strip, pole, motion\n"
    "- Fitness: fitness, gym, yoga, athletic, leggings\n"
    "- Mirror: mirror, reflection, selfie, bathroom, bedroom\n"
    "- Bedroom: bedroom, bed, sheets, morning light, intimate\n"
    "- Massage: massage, oiled, back, relaxed, table\n"
    "- responde SOLO con el motion prompt."
)

FOCUS_INSTRUCTIONS = {
    "movimiento": "Enfoque movimiento: prioriza la accion corporal y su progresion; la camara queda secundaria.",
    "camara": "Enfoque camara: el movimiento de camara debe ser el protagonista; el cuerpo solo reacciona.",
    "accion": "Enfoque accion: describe una accion fisica concreta y visible, sin coreografia extra.",
    "expresion": "Enfoque expresion: prioriza cara, mirada y microgestos; evita movimiento corporal grande.",
}

STRENGTH_INSTRUCTIONS = {
    "fiel": "Fuerza fiel: no anadas acciones, objetos ni adjetivos que no esten en el texto; reformula lo minimo.",
    "balanceado": "Fuerza balanceada: puedes precisar camara y movimiento secundario sin cambiar la accion pedida.",
    "creativo": "Fuerza creativa: puedes enriquecer camara, luz y movimiento secundario, pero no cambiar el sujeto ni la accion.",
}


def clean_motion(text) -> str:
    """Una linea limpia (strip + colapso de espacios); comillas envolventes fuera.

    Misma semantica que `_clean_motion` legacy, con EngineError.
    """
    if not isinstance(text, str) or not text.strip():
        raise EngineError("motion: el modelo no devolvio motion prompt")
    cleaned = " ".join(text.split())
    for quote in ('"', "'", "`"):
        if len(cleaned) > 1 and cleaned.startswith(quote) and cleaned.endswith(quote):
            cleaned = cleaned[1:-1].strip()
    if not cleaned:
        raise EngineError("motion: motion prompt vacio tras limpieza")
    return cleaned


def wan_guidance(payload: dict) -> dict[str, bool | int]:
    """Valida solo las indicaciones de movimiento que cambian el prompt I2V."""
    controls: dict[str, bool | int] = {}
    for key in ("outfit_change", "preserve_pose", "preserve_identity", "fixed_camera"):
        value = payload.get(key, False)
        if not isinstance(value, bool):
            raise EngineError(f"{key} debe ser un booleano")
        if value:
            controls[key] = True
    strength = payload.get("motion_strength", 100)
    if type(strength) is not int or not 0 <= strength <= 100:
        raise EngineError("motion_strength debe ser un entero entre 0 y 100")
    if strength < 100:
        controls["motion_strength"] = strength
    return controls


def guide_wan_prompt(positive: str, negative: str, guidance: dict) -> tuple[str, str]:
    """Aplica cada indicación una vez, incluso al reutilizar el texto del asistente."""
    cues = []
    avoid = []
    if guidance.get("outfit_change"):
        cues.append("Only the outfit visibly changes in one continuous shot while the body stays still.")
        avoid.extend(("jumping", "bouncing", "body movement", "unrelated actions", "scene cuts"))
    if guidance.get("preserve_pose"):
        cues.append("The original pose and hand positions stay fixed.")
        avoid.extend(("pose changes", "limb movement"))
    if guidance.get("preserve_identity"):
        cues.append("The same face, hair and identity are preserved.")
        avoid.extend(("identity drift", "face morphing"))
    if guidance.get("fixed_camera"):
        cues.append("The camera stays fixed with unchanged framing.")
        avoid.extend(("camera movement", "pan", "zoom"))
    strength = guidance.get("motion_strength", 100)
    if strength < 100:
        level = "minimal" if strength < 25 else "subtle" if strength < 60 else "restrained"
        cues.append(f"Motion is {level} and smooth.")
        avoid.extend(("exaggerated motion", "sudden movement"))
    if negative == MOTION_NEGATIVE and (
        guidance.get("outfit_change") or guidance.get("preserve_pose") or strength < 100
    ):
        negative = negative.replace("static image, no motion, ", "")
    for cue in cues:
        if cue.lower() not in positive.lower():
            separator = " " if positive.endswith((".", "!", "?")) else ". "
            positive = positive + separator + cue if positive else cue
    existing = {item.strip().lower() for item in negative.split(",")}
    for tag in avoid:
        if tag not in existing:
            negative = f"{negative}, {tag}" if negative else tag
    return positive, negative


def write_motion(
    text,
    rating: str = "nsfw",
    llm: LlmFn | None = None,
    focus: str | None = None,
    strength: str | None = None,
    guidance: dict | None = None,
) -> dict[str, str]:
    """Escribe el motion positivo con el LLM y aplica la guía I2V opcional.

    `llm(system, user) -> str` es obligatorio (EngineError si falta); el rating
    debe ser `sfw` o `nsfw`; el texto debe ser no vacío. `focus` y `strength`
    son opcionales y se añaden como contexto cuando son compatibles.
    """
    if not isinstance(text, str) or not text.strip():
        raise EngineError("motion: movimiento vacio")
    if rating not in ("nsfw", "sfw"):
        raise EngineError(f"motion: rating invalido {rating!r}; usar nsfw|sfw")
    focus_value = None
    if focus is not None:
        if focus not in ("movimiento", "camara", "accion", "expresion"):
            raise EngineError(f"motion: focus invalido {focus!r}")
        focus_value = focus
    strength_value = None
    if strength is not None:
        if strength not in ("fiel", "balanceado", "creativo"):
            raise EngineError(f"motion: strength invalido {strength!r}")
        strength_value = strength
    if llm is None:
        raise EngineError("LLM no inyectado")
    user = (
        "movimiento: " + text.strip()
        + "\nrating: " + rating
    )
    guidance = wan_guidance(guidance or {})
    system = SYS_PROMPT_MOTION
    if guidance:
        rules, _ = guide_wan_prompt("", "", guidance)
        system = (
            "Escribe solo el movimiento solicitado para Wan I2V en una frase breve en ingles, "
            "en presente, sin etiquetas ni preambulo. Todos los personajes son adultos (21+). "
            "Conserva los detalles solicitados y respeta el rating. No inventes acciones, "
            "personajes, objetos ni cambios de plano. Respeta estas restricciones sin repetirlas "
            "porque se anaden automaticamente al final del prompt. " + rules
        )
        if guidance.get("outfit_change"):
            system += (
                "\nPrioriza el cambio de vestuario. Incluye literalmente el texto del usuario "
                "con las prendas, colores y materiales de destino. No inventes otra ropa."
            )
        if guidance.get("outfit_change") or guidance.get("preserve_pose"):
            focus_value = None
            strength_value = "fiel"
        elif strength_value != "fiel":
            strength_value = None
        if guidance.get("fixed_camera") and focus_value == "camara":
            focus_value = None
    if focus_value:
        system += "\n" + FOCUS_INSTRUCTIONS[focus_value]
        user += "\nfocus: " + focus_value
    if strength_value:
        user += "\nstrength: " + strength_value
        system += "\n" + STRENGTH_INSTRUCTIONS[strength_value]
    user += "\nEscribe solo el motion prompt en ingles."
    raw = llm(system, user)
    if not isinstance(raw, str):
        raise EngineError("motion: el LLM no devolvio texto")
    positive = clean_motion(raw)
    if guidance.get("outfit_change"):
        requested = clean_motion(text)
        if requested.lower() not in positive.lower():
            positive = requested
    positive, negative = guide_wan_prompt(positive, MOTION_NEGATIVE, guidance)
    return {"motion_positive": positive, "motion_negative": negative}


__all__ = [
    "MOTION_NEGATIVE",
    "SYS_PROMPT_MOTION",
    "clean_motion",
    "guide_wan_prompt",
    "load_local_llm",
    "wan_guidance",
    "write_motion",
]
