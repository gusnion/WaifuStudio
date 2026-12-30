"""Tests CPU del motion de video (F4). Sin red, GPU ni LLM real.

El golden de `SYS_PROMPT_MOTION`/`MOTION_NEGATIVE` está INTERNALIZADO como
literal certificado (copiado exacto del legacy retirado el 2026-09-26 y
archivado en `data\\gates\\m10\\evidencia-legacy\\motion.py`, fuera de git):
la suite no depende de ninguna ruta legacy en disco.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.engine import EngineError
from app.enhancer import load_local_llm as enhancer_load_local_llm
from app.motion import (
    MOTION_NEGATIVE,
    SYS_PROMPT_MOTION,
    clean_motion,
    guide_wan_prompt,
    load_local_llm,
    wan_guidance,
    write_motion,
)

GOLDEN_MOTION_NEGATIVE = (
    "worst quality, low quality, blurry, static image, no motion, mosaic censoring, "
    "bar censor, child, teen, loli, young-looking, deformed hands, extra limbs"
)

GOLDEN_SYS_PROMPT_MOTION = (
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


class FakeLLM:
    def __init__(self, output: str = "She walks slowly.") -> None:
        self.output = output
        self.calls: list[tuple[str, str]] = []

    def __call__(self, system: str, user: str):
        self.calls.append((system, user))
        return self.output


class GoldenTests(unittest.TestCase):
    def test_sys_prompt_es_el_contrato_wan(self):
        self.assertEqual(SYS_PROMPT_MOTION, GOLDEN_SYS_PROMPT_MOTION)

    def test_motion_negative_es_la_copia_certificada_del_legacy(self):
        self.assertEqual(MOTION_NEGATIVE, GOLDEN_MOTION_NEGATIVE)

    def test_sys_prompt_estructura(self):
        self.assertTrue(SYS_PROMPT_MOTION.startswith("Eres el escritor de motion prompts"))
        self.assertTrue(SYS_PROMPT_MOTION.endswith("responde SOLO con el motion prompt."))
        self.assertIn("HARD RULE", SYS_PROMPT_MOTION)
        self.assertIn("slow push-in", SYS_PROMPT_MOTION)
        self.assertIn("una sola toma continua", SYS_PROMPT_MOTION)
        self.assertNotIn("\r", SYS_PROMPT_MOTION)

    def test_loader_se_reutiliza_de_enhancer(self):
        self.assertIs(load_local_llm, enhancer_load_local_llm)


class CleanMotionTests(unittest.TestCase):
    def test_colapsa_espacios_y_saltos(self):
        self.assertEqual(clean_motion("  She   walks.\nSlowly.  "), "She walks. Slowly.")

    def test_quita_comillas_envolventes(self):
        self.assertEqual(clean_motion('"She walks."'), "She walks.")
        self.assertEqual(clean_motion("'She walks.'"), "She walks.")
        self.assertEqual(clean_motion("`She walks.`"), "She walks.")

    def test_no_toca_comillas_no_envolventes(self):
        self.assertEqual(clean_motion('She said "go" then left.'), 'She said "go" then left.')

    def test_texto_vacio_lanza_engine_error(self):
        for value in ("", "   ", "\n\t ", None, 42):
            with self.subTest(value=value):
                with self.assertRaises(EngineError):
                    clean_motion(value)


class WanGuidanceTests(unittest.TestCase):
    def test_defaults_and_render_only_options_leave_prompts_untouched(self):
        payload = {"outfit_change": False, "motion_strength": 100, "wan_cfg": 3, "motion_mask": "x"}
        self.assertEqual(wan_guidance(payload), {})
        self.assertEqual(guide_wan_prompt("  Hello ", "test", payload), ("  Hello ", "test"))
        self.assertEqual(wan_guidance({"text": "x", "fixed_camera": True, "motion_strength": 0}),
                         {"fixed_camera": True, "motion_strength": 0})

    def test_strict_json_types_and_range(self):
        for key in ("outfit_change", "preserve_pose", "preserve_identity", "fixed_camera"):
            for value in ("false", 1, None):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(EngineError, key):
                    wan_guidance({key: value})
        for value in (False, 101, -1, "20", 20.0, None):
            with self.subTest(value=value), self.assertRaisesRegex(EngineError, "motion_strength"):
                wan_guidance({"motion_strength": value})

    def test_guidance_is_idempotent_and_keeps_custom_negative(self):
        guidance = {"outfit_change": True, "preserve_pose": True, "preserve_identity": True,
                    "fixed_camera": True, "motion_strength": 10}
        positive, negative = guide_wan_prompt("A red coat", "glitches, zoom", guidance)
        for cue in ("red coat", "one continuous shot", "pose", "identity", "camera", "minimal"):
            self.assertIn(cue, positive)
        for tag in ("glitches", "pose changes", "identity drift", "camera movement", "sudden movement"):
            self.assertIn(tag, negative)
        self.assertEqual(negative.count("zoom"), 1)
        self.assertEqual(guide_wan_prompt(positive, negative, guidance), (positive, negative))

    def test_assistant_retains_outfit_even_if_model_substitutes_an_action(self):
        from app.routes.prompt import api_motion

        llm = FakeLLM("She walks in a blue coat.")
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(llm=llm)))
        payload = {"text": "red silk dress", "focus": "camara", "strength": "creativo",
                   "outfit_change": True, "fixed_camera": True}
        result = api_motion(request, payload)
        system, user = llm.calls[0]
        self.assertIn("red silk dress", user)
        self.assertNotIn("conserva identidad, ropa", system)
        self.assertNotIn("Enfoque camara", system)
        self.assertNotIn("Fuerza creativa", system)
        positive = result["motion_positive"]
        self.assertTrue(positive.startswith("red silk dress"))
        self.assertNotIn("walks", positive)
        self.assertIn("body stays still", positive)
        self.assertIn("camera stays fixed", positive)
        self.assertNotIn("no motion", result["motion_negative"])
        self.assertIn("bouncing", result["motion_negative"])
        self.assertIn("deformed hands", result["motion_negative"])
        with self.assertRaisesRegex(EngineError, "fixed_camera"):
            api_motion(request, {**payload, "fixed_camera": "false"})
        self.assertEqual(len(llm.calls), 1)

    def test_pose_disables_body_action_but_keeps_requested_motion(self):
        llm = FakeLLM("Her hair moves gently.")
        result = write_motion("pelo al viento", llm=llm, focus="movimiento",
                              guidance={"preserve_pose": True, "motion_strength": 40})
        system, _ = llm.calls[0]
        self.assertNotIn("accion corporal", system)
        self.assertTrue(result["motion_positive"].startswith("Her hair moves gently."))
        self.assertIn("subtle", result["motion_positive"])
        self.assertNotIn("camera movement", result["motion_negative"])


class WriteMotionTests(unittest.TestCase):
    MOTION = "la chica camina"

    def test_resultado_y_negativo_fijo(self):
        llm = FakeLLM('  "She walks   slowly."\n')
        result = write_motion(self.MOTION, rating="nsfw", llm=llm)
        self.assertEqual(
            result,
            {"motion_positive": "She walks slowly.", "motion_negative": MOTION_NEGATIVE},
        )

    def test_mensajes_al_llm(self):
        llm = FakeLLM()
        write_motion(self.MOTION, rating="sfw", llm=llm)
        self.assertEqual(len(llm.calls), 1)
        system, user = llm.calls[0]
        self.assertEqual(system, SYS_PROMPT_MOTION)
        self.assertTrue(user.startswith("movimiento: la chica camina"))
        self.assertIn("rating: sfw", user)
        self.assertIn("Escribe solo el motion prompt en ingles.", user)

    def test_focus_y_strength_se_envian_al_llm(self):
        llm = FakeLLM()
        write_motion(
            self.MOTION,
            rating="sfw",
            llm=llm,
            focus="camara",
            strength="creativo",
        )
        system, user = llm.calls[0]
        self.assertIn("focus: camara", user)
        self.assertIn("strength: creativo", user)
        self.assertIn("Enfoque camara", system)
        self.assertIn("Fuerza creativa", system)

    def test_focus_invalido_lanza_engine_error(self):
        with self.assertRaises(EngineError):
            write_motion(self.MOTION, llm=FakeLLM(), focus="otro")

    def test_strength_invalido_lanza_engine_error(self):
        with self.assertRaises(EngineError):
            write_motion(self.MOTION, llm=FakeLLM(), strength="extremo")

    def test_rating_por_defecto_nsfw(self):
        llm = FakeLLM()
        write_motion(self.MOTION, llm=llm)
        _system, user = llm.calls[0]
        self.assertIn("rating: nsfw", user)

    def test_texto_se_normaliza(self):
        llm = FakeLLM()
        write_motion("  la chica camina  ", llm=llm)
        _system, user = llm.calls[0]
        self.assertIn("movimiento: la chica camina\n", user)

    def test_movimiento_vacio_lanza_engine_error(self):
        for value in ("", "   ", None, 7):
            with self.subTest(value=value):
                with self.assertRaises(EngineError):
                    write_motion(value, llm=FakeLLM())

    def test_rating_invalido_lanza_engine_error(self):
        with self.assertRaises(EngineError):
            write_motion(self.MOTION, rating="explicit", llm=FakeLLM())

    def test_sin_llm_lanza_engine_error(self):
        with self.assertRaises(EngineError) as ctx:
            write_motion(self.MOTION)
        self.assertEqual(str(ctx.exception), "LLM no inyectado")

    def test_llm_no_texto_lanza_engine_error(self):
        with self.assertRaises(EngineError):
            write_motion(self.MOTION, llm=lambda _s, _u: None)

    def test_llm_vacio_lanza_engine_error(self):
        with self.assertRaises(EngineError):
            write_motion(self.MOTION, llm=lambda _s, _u: "   ")


if __name__ == "__main__":
    unittest.main()
