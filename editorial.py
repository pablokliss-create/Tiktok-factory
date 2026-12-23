"""Deterministic V7 editorial assembly and conservative, offline quality gates.

No model or translator is hidden in this module.  A draft must already contain
Portuguese editorial text.  Language detection is deliberately a heuristic:
it catches common English/RSS contamination but does not prove language or
factual accuracy.  Timing is a *plan*, not a measurement of synthesized audio.
The renderer must still measure the actual voice track and perform video QA.
"""

from __future__ import annotations

import math
import re
import unicodedata
from copy import deepcopy
from typing import Any

SCHEMA_VERSION = 2
VALIDATOR_VERSION = "v7.1"
EDITORIAL_STYLE = "v7_maquete_viral"
SCENE_ROLES = (
    "gancho", "contexto", "etapa_1", "etapa_2", "detalhe", "limite",
    "resultado", "fechamento",
)

STYLE_GUIDE = (
    "V7 Maquete Viral: oito cenas de maquetes isométricas diurnas, com o mesmo "
    "cenário, escala, materiais e câmera coerentes. Comece com uma pergunta "
    "concreta em até doze palavras; explique o mecanismo ou a sequência dos "
    "fatos; mostre um limite e termine com uma conclusão que responda ao gancho. "
    "Cada cena deve ter uma ação visual específica, ligada à sua fala, sem "
    "apresentador e sem ambientes futuristas genéricos. Use setas, cortes e "
    "comparações; aplique rótulos e números na edição, sem pedir ao gerador de "
    "imagens para desenhar texto. Legendas curtas em português com destaque "
    "seletivo. Não invente fatos, números, falas de pessoas ou consequências. "
    "Diferencie alegação, resultado observado e hipótese. Não prometa viralizar."
)

PRODUCTION_DEFAULTS = {
    "engine": "MoneyPrinterTurbo",
    "voice_name": "pt-BR-AntonioNeural",
    "video_aspect": "9:16",
    "duration_target_seconds": 45,
    "fps": 30,
    "loudness_target_lufs": -14.2,
    "visual_style": "maquete_isometrica_diurna",
    "scene_count": 8,
    "presenter": False,
    "subtitles": {"enabled": True, "style": "frases_curtas_com_destaque"},
}


class EditorialError(ValueError):
    """A draft is incomplete or failed an explicit quality gate."""

    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__("; ".join(self.errors))


def _fold(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )


def word_count(text: str) -> int:
    """Count spoken tokens consistently, including numbers and acronyms."""
    return len(re.findall(r"[^\W_]+(?:[’'\-][^\W_]+)*", text, re.UNICODE))


_PT_WORDS = set("""
    a o as os um uma uns umas de da do das dos em no na nos nas por para com
    sem que e ou mas se ao aos pelo pela pelos pelas este esta isso isto essa
    esse estas estes essas esses aqui ali onde como porque quando quem qual
    quais cada entre sobre depois antes durante ainda agora apenas mesmo mesma
    mais menos muito muitos muita muitas nao sim foi foram ser estar tem teve
    sera seria pode podem vai vao diz dizem mostra mostram conta fica ficam
    faz fazem fizeram fazer ter ate tambem ja so seu sua seus suas voce voces
    nos nosso nossa nossos nossas ele ela eles elas meu minha dele dela esta
    sao ha eram era estamos sendo segundo quanto quantos quanto tanto todo
    todos toda todas outro outra outros outras dentro fora lado parte ponto
    forma meio atraves seguir veja ver entender entenda acompanha acompanhe
    tecnologia ciencia curiosidade curiosidades espaco seguranca dados dado
    inteligencia artificial humano humanos humana humanas conta contas nuvem
    arquivo arquivos acesso copia copias local locais recuperacao recuperado
    recuperados recuperar voltou voltem voltaram retorno resultado resultados
    sistema sistemas servico servicos fornecedor empresa emissora emissoras
    capacidade dependencia perda perdas perdido perdidos bloqueio bloqueado
    bloqueados fechado aberta aberto porta portas chave chaves cadeado backup
    armazenamento memoria memorias redes rede internet ataques ataque digital
    digitais protecao defesa defesas risco riscos perigo perigos decisao decisoes
    alerta alertas equipes equipe especialistas especialista profissionais lideres
    gestores gestao trabalho tecnologia infraestrutura pressao capacidade limite
    limites diferenca diferencas real realidade alegacao alegacoes processo acao
    judicial judiciario mae filha pais familia adolescente adolescentes crianca
    criancas conversa conversas conselho conselhos investigacao investigacoes
    relato relatos relata relatam afirma afirmou afirmam acusacao denuncia
    reportagem reportagens jornalista jornalistas contexto comprovado confirmado
    checagem fonte fontes informacao informacoes conclusao conclusoes fatos fato
    tribunal julgamento julgado juizo critica pergunta perguntas resposta
    respostas tela telas video videos foto fotos imagem imagens fotografia
    fotografias sol solar solares ceu dias dia ano anos meses mes horas hora
    minutos minuto segundos segundo terra luz sombra sombras rastro rastros
    percurso movimento passagem passa passou girar gira volta voltas caminho
    caminhos horizonte camera cameras lata latas furo furos papel registro
    registros registrar registrado registradas exposicao exposicoes panoramica
    panorama longa longo longos longas trilhas curvas linha linhas lente lentes
    pequeno pequena pequenas pequenos quatro duas dois tres cinco oito nove dez
    cento exemplo exemplos mapa mapas montagem maquete maquetes miniatura
    miniaturas isometrica isometricas isometrico diurna diurno cena cenas corte
    cortes setas seta ampliacao zoom animacao animacoes desenho desenhos objeto
    objetos mesa mesas bancada bancadas laboratorio pesquisa pesquisas estudo
    estudos cientista cientistas quimico quimicos carbono dioxido ar plastico
    plasticos material materiais reciclagem reciclavel reciclaveis reciclado
    reciclados mineral minerais calcio carbonato capturado capturar captura
    conversao converter transformacao transformar transforma reage reacao
    reacoes misturar mistura componentes moleculas molecula ambiente ambiental
    condensacao sintese amina guanidina produto produtos polimero polimeros
    reutilizavel reutilizacao descarte energia escala industrial mercado teste
    testes testado demonstracao demonstrado prototipo validacao comercial
    economia condicao condicoes temperatura processo processamento custo custos
    duracao quantidade experimento experimentos laboratorio laboratorio producao
    fundo claro clara iluminacao consistente consistente legivel simples mostra
    mostrar destaque destacar destaca surgem surge aparecem aparece desaparece
    desaparecem desaparecimento acende apaga abrir abre fechar fecha montar
    monta mover move desloca separar separa aproxima entra sai marca troca
    transforma conecta avanca retorna sobe desce cruza segue pisca forma revela
    desenha amplia percorre ilumina divide compara transfere simbolo simbolos
    demonstra mantem fixa fixo fixa fixas representa representacao esquema
    esquemas simbolica simbolico original autoral diagrama legendas legenda
    controle controles independencia resistente resistente fragmentos etapas
    etapa gestos recuperando convertendo formando guardado guardada guardadas
    guardados preserva preservacao futuro futuro responsavel responsaveis
    terabyte terabytes gigabyte gigabytes megabyte megabytes milhao milhoes
    bilhao bilhoes porcento percentual percentuais satelite satelites
""".split())

_EN_WORDS = set("""
    the and of to in with without from into about after before during between
    through their they them this that these those its it which what who why how
    when where does did has have had is are was were be been being will would
    should could can cannot not your you our an but for on at by out than then
    only some all more most less may might over under while until also still
    new latest today tomorrow yesterday news science technology security space
    cybersecurity leaders leader alright learned important lessons losing lost
    access cloud provider service ghosted chemists chemist turn turns dioxide
    recyclable plastic recycling gets captured mineral mom sues says urged teen
    daughter run away chatbot parents emotional vampires freedom lawsuit told
    pinhole solargraph december november october january february march april
    june july august september massive uptick driven cyberattacks notice alarmed
    freaked ability defend attackers worst come high impact visual representing
    cinematic lighting technical details schematics graphics footage modern
    futuristic environment dynamic transitions groundbreaking revolutionary
    find click read subscribe sign login home archive submissions index search
    calendar education discuss discover picture day written professional
    astronomer originalannotated published reports confirm breakthrough first
    ever explained mystery story real world discovered discovery everything
    future stores storage recovered files vault diagram arrows shows show opens
    closes moves move camera model failure fail update updates breaking cool
""".split()) - _PT_WORDS

_NAMES = set("""
    nasa pbs nine google gemini youtube microsoft openai anthropic claude
    chatgpt riken mit ars technica techcrunch wired verge ciso cisos ia ai
    co2 co h2o o2 led rgb cpu gpu apod rss html api tiktok antonio neural
    windows linux macos ios android iphone ibm aws azure amazon spacex
    starship webb hubble moneyprinterturbo pt br tb gb mb kb 3d 2d
""".split())

_ENGLISH_PHRASES = re.compile(
    r"\b(?:cybersecurity leaders|pinhole panorama solargraph|chemists turn|"
    r"mom sues|says gemini|during recycling|carbon dioxide from|"
    r"important lessons|high impact visual|technical details|modern futuristic|"
    r"massive uptick|driven cyberattacks|has cisos|secure your freedom|"
    r"the cloud|the data|the source|you know|did you|is not|are not|"
    r"from the|into the|of the|to the|in the|with the|on the)\b",
    re.IGNORECASE,
)
_BOILERPLATE = re.compile(
    r"today[’']?s apod|archive\s+submissions|index\s+search|search\s+calendar|"
    r"education\s+about\s+discuss|original\s*annotated|originalannotated|"
    r"astronomy picture of the day|discover the cosmos|skip to (?:main )?content|"
    r"cookie preferences|accept (?:all )?cookies|read more|continue reading|"
    r"pular para o conte[uú]do|aceitar (?:todos os )?cookies|menu de navega[cç][aã]o",
    re.IGNORECASE,
)
_CLICHES = re.compile(
    r"100\s*%\s*real|cem por cento real|fatos verificados|muda completamente|"
    r"os novos dados confirmam|isso acabou de acontecer|"
    r"abre portas para aplica[cç][oõ]es|impacto pr[aá]tico dessa revela[cç][aã]o|"
    r"o resultado final surpreendeu at[eé] mesmo|"
    r"tudo come[cç]ou com uma s[eé]rie de eventos|"
    r"transformar o setor nos pr[oó]ximos meses|"
    r"acompanhe o canal para as pr[oó]ximas atualiza[cç][oõ]es|"
    r"deixe nos coment[aá]rios a sua teoria",
    re.IGNORECASE,
)
_HTML = re.compile(r"<\s*/?\s*[A-Za-z!][^>]*>|&(?:#x[0-9a-f]+|#\d+|[a-z][a-z0-9]+);", re.I)
_VISUAL_STYLE = re.compile(r"\b(?:maquetes?|miniaturas?|isom[eé]tric[ao]s?)\b", re.I)
_VISUAL_ACTION = re.compile(
    r"\b(?:anim\w*|mov\w*|desloc\w*|acend\w*|apag\w*|abr\w*|fech\w*|"
    r"gir\w*|separ\w*|aproxim\w*|mostr\w*|entr\w*|sai\w*|marc\w*|"
    r"troc\w*|pass\w*|apare\w*|transform\w*|conect\w*|bloque\w*|"
    r"avanç\w*|retorn\w*|sob\w*|desc\w*|cruz\w*|segu\w*|pisc\w*|"
    r"form\w*|revel\w*|desenh\w*|setas?|linhas?|cort\w*|zoom|"
    r"ampli\w*|percorr\w*|destac\w*|ilumin\w*|divid\w*|mont\w*|"
    r"sobrep\w*|compar\w*|transfer\w*|exib\w*|represent\w*)\b", re.I
)


def _is_portuguese(text: str, *, hashtag: bool = False) -> bool:
    """Conservative lexical gate; unknown short proper names remain ambiguous."""
    normalized = _fold(text)
    if _ENGLISH_PHRASES.search(normalized):
        return False
    tokens = re.findall(r"[^\W_]+", normalized, re.UNICODE)
    words = [token for token in tokens if not token.isdigit() and token not in _NAMES]
    if not words:
        return True
    english = sum(token in _EN_WORDS for token in words)
    portuguese = sum(token in _PT_WORDS for token in words)
    if english >= 2 or (english and portuguese == 0):
        return False
    if english and len(words) <= 4:
        return False
    if hashtag:
        # Joined Portuguese tags are common; a word list cannot segment them.
        return english == 0
    if portuguese or re.search(r"[ãõçáéíóúâêôà]", text, re.I):
        return True
    # Acronyms and proper names have been removed above. Unknown longer prose
    # needs review instead of an unsupported assumption that it is Portuguese.
    return False


def _visible_text_errors(text: Any, field: str, *, hashtag: bool = False) -> list[str]:
    if not isinstance(text, str) or not text.strip():
        return [f"schema: {field} deve ser texto não vazio"]
    errors = []
    if _HTML.search(text):
        errors.append(f"html: {field} contém marcação ou entidade HTML")
    if _BOILERPLATE.search(text):
        errors.append(f"boilerplate: {field} contém navegação ou texto institucional do site")
    if _CLICHES.search(text):
        errors.append(f"cliche: {field} contém exagero ou frase genérica proibida")
    if not _is_portuguese(text, hashtag=hashtag):
        errors.append(f"language: {field} não passou na verificação heurística de português")
    return errors


def _duration_bounds(target: Any) -> tuple[int, int]:
    if type(target) is not int or not 35 <= target <= 65:
        raise EditorialError("timing: duration_target_seconds deve ser inteiro entre 35 e 65")
    # At the standard 45 seconds every scene is 3..8 seconds. Longer accepted
    # formats need a slightly higher upper bound; the opening stays <=5 s.
    return 3, max(8, math.ceil(target / 8) + 2)


def _allocate_durations(lines: list[str], target: int) -> list[int]:
    minimum, maximum = _duration_bounds(target)
    counts = [word_count(line) for line in lines]
    if any(count == 0 for count in counts):
        raise EditorialError("voice: cada cena precisa de uma fala")
    if counts[0] > 12:
        raise EditorialError("hook: o gancho deve ter no máximo 12 palavras")
    upper = [5] + [maximum] * 7
    lower = [max(minimum, math.ceil(count * 60 / 200)) for count in counts]
    if any(low > high for low, high in zip(lower, upper)) or sum(lower) > target or sum(upper) < target:
        raise EditorialError("timing: as falas não cabem nas cenas sem exceder 200 palavras por minuto")
    durations = lower[:]
    total_words = sum(counts)
    desired = [target * count / total_words for count in counts]
    while sum(durations) < target:
        available = [index for index in range(8) if durations[index] < upper[index]]
        index = max(available, key=lambda value: (desired[value] - durations[value], -value))
        durations[index] += 1
    return durations


def compose_package(draft: dict, *, duration_target_seconds: int = 45) -> dict:
    """Assemble a faithful timeline and reject rather than repair poor writing."""
    _duration_bounds(duration_target_seconds)
    if not isinstance(draft, dict):
        raise EditorialError("schema: o pacote editorial deve ser um objeto")
    scenes = draft.get("scene_plan")
    if not isinstance(scenes, list) or len(scenes) != 8 or any(not isinstance(scene, dict) for scene in scenes):
        raise EditorialError("schema: scene_plan deve conter exatamente oito objetos")
    lines = [scene.get("voice_line") for scene in scenes]
    if any(not isinstance(line, str) or not line.strip() for line in lines):
        raise EditorialError("voice: todas as cenas precisam de voice_line textual não vazio")
    # Strip only outer whitespace; never truncate, translate or embellish text.
    lines = [line.strip() for line in lines]
    durations = _allocate_durations(lines, duration_target_seconds)
    package = deepcopy(draft)
    package["schema_version"] = SCHEMA_VERSION
    package["editorial_style"] = EDITORIAL_STYLE
    package["hook"] = lines[0]
    package["script"] = " ".join(lines)
    cursor = 0
    for index, (scene, line, duration) in enumerate(zip(package["scene_plan"], lines, durations)):
        scene.update({
            "scene": index + 1,
            "role": SCENE_ROLES[index],
            "voice_line": line,
            "duration_seconds": duration,
            "start_seconds": cursor,
            "end_seconds": cursor + duration,
        })
        cursor += duration
    errors = validate_editorial(package, duration_target_seconds=duration_target_seconds)
    if errors:
        raise EditorialError(errors)
    return package


def validate_editorial(package: dict, *, duration_target_seconds: int = 45) -> list[str]:
    """Return explicit failures without changing a draft or making network calls."""
    if not isinstance(package, dict):
        return ["schema: o pacote editorial deve ser um objeto"]
    errors: list[str] = []
    try:
        minimum, maximum = _duration_bounds(duration_target_seconds)
    except EditorialError as exc:
        return exc.errors
    if type(package.get("schema_version")) is not int or package.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema: schema_version deve ser {SCHEMA_VERSION}")
    if package.get("editorial_style") != EDITORIAL_STYLE:
        errors.append(f"schema: editorial_style deve ser {EDITORIAL_STYLE}")
    for field in ("title", "angle", "summary", "caption", "hook", "script"):
        errors.extend(_visible_text_errors(package.get(field), field))
    for field in ("hashtags", "visual_keywords"):
        values = package.get(field)
        if not isinstance(values, list) or not 1 <= len(values) <= 10:
            errors.append(f"schema: {field} deve conter de um a dez textos")
            continue
        for index, value in enumerate(values):
            errors.extend(_visible_text_errors(value, f"{field}[{index}]", hashtag=field == "hashtags"))
            if field == "hashtags" and isinstance(value, str) and not re.fullmatch(r"#[\w]+", value, re.UNICODE):
                errors.append(f"schema: hashtags[{index}] deve ser uma hashtag sem espaços")

    scenes = package.get("scene_plan")
    if not isinstance(scenes, list) or len(scenes) != 8:
        errors.append("schema: scene_plan deve conter exatamente oito cenas")
        return errors
    lines: list[str] = []
    durations: list[int] = []
    cursor = 0
    normalized_lines = set()
    for index, scene in enumerate(scenes):
        label = f"scene_plan[{index}]"
        if not isinstance(scene, dict):
            errors.append(f"schema: {label} deve ser um objeto")
            continue
        if type(scene.get("scene")) is not int or scene.get("scene") != index + 1:
            errors.append(f"schema: {label}.scene deve ser {index + 1}")
        if scene.get("role") != SCENE_ROLES[index]:
            errors.append(f"schema: {label}.role deve ser {SCENE_ROLES[index]}")
        for field in ("voice_line", "visual_direction", "on_screen_text"):
            errors.extend(_visible_text_errors(scene.get(field), f"{label}.{field}"))
        line = scene.get("voice_line")
        if isinstance(line, str):
            lines.append(line)
            if "\n" in line or "\r" in line:
                errors.append(f"voice: {label}.voice_line deve ocupar uma única linha")
            if not re.search(r"[.!?][\"”’')\]]*$", line.rstrip()) or re.search(r"(?:\.\.\.|…|\[\.\.\.\])\s*$", line):
                errors.append(f"voice: {label}.voice_line parece truncada ou não tem pontuação final")
            if line.count("“") != line.count("”") or line.count('"') % 2 or line.count("(") != line.count(")"):
                errors.append(f"voice: {label}.voice_line contém aspas ou parênteses sem fechamento")
            normalized = re.sub(r"[^\w]+", " ", _fold(line)).strip()
            if normalized in normalized_lines:
                errors.append(f"duplicate: {label}.voice_line repete outra cena")
            normalized_lines.add(normalized)
            if index == 0 and word_count(line) > 12:
                errors.append("hook: o gancho deve ter no máximo 12 palavras")
        visual = scene.get("visual_direction")
        if isinstance(visual, str) and (word_count(visual) < 7 or len(visual) < 40 or not _VISUAL_STYLE.search(visual) or not _VISUAL_ACTION.search(visual)):
            errors.append(f"visual: {label} precisa de maquete e ação visual específica")
        on_screen = scene.get("on_screen_text")
        if isinstance(on_screen, str) and (word_count(on_screen) > 7 or len(on_screen) > 60):
            errors.append(f"caption: {label}.on_screen_text excede sete palavras ou 60 caracteres")
        if "fact_ids" in scene and (
            not isinstance(scene["fact_ids"], list)
            or any(not isinstance(value, str) or not value.strip() for value in scene["fact_ids"])
        ):
            errors.append(f"schema: {label}.fact_ids deve ser uma lista de identificadores textuais")
        duration = scene.get("duration_seconds")
        if type(duration) is not int or not minimum <= duration <= (5 if index == 0 else maximum):
            errors.append(f"timing: {label}.duration_seconds está fora do limite permitido")
            continue
        durations.append(duration)
        for field, expected in (("start_seconds", cursor), ("end_seconds", cursor + duration)):
            if type(scene.get(field)) is not int or scene.get(field) != expected:
                errors.append(f"timing: {label}.{field} deve ser {expected}, sem lacuna ou sobreposição")
        cursor += duration
        if isinstance(line, str) and word_count(line) * 60 / duration > 200:
            errors.append(f"voice: {label} excede 200 palavras por minuto")
    if len(durations) == 8 and sum(durations) != duration_target_seconds:
        errors.append(f"timing: cenas somam {sum(durations)} segundos; meta é {duration_target_seconds}")
    if len(lines) == 8:
        expected_script = " ".join(lines)
        if package.get("script") != expected_script:
            errors.append("script: a narração deve ser exatamente a concatenação das oito falas")
        if package.get("hook") != lines[0]:
            errors.append("hook: o gancho deve ser exatamente a primeira fala")
        words = word_count(expected_script)
        rate = words * 60 / duration_target_seconds
        if not 100 <= rate <= 175:
            errors.append(f"voice: {words} palavras para {duration_target_seconds}s resulta em {rate:.1f} ppm; permitido 100–175")
    return list(dict.fromkeys(errors))


def validate_job(job: dict) -> list[str]:
    """Validate the production-facing job; original source material is separate."""
    if not isinstance(job, dict):
        return ["schema: o job deve ser um objeto"]
    production = job.get("production")
    if not isinstance(production, dict):
        return ["schema: production deve ser um objeto"]
    target = production.get("duration_target_seconds")
    errors = validate_editorial(job, duration_target_seconds=target)
    if job.get("language") != "pt-BR":
        errors.append("language: language deve ser pt-BR")
    if "topic" in job:
        errors.extend(_visible_text_errors(job["topic"], "topic"))
    for field, expected in (("video_aspect", "9:16"), ("fps", 30), ("scene_count", 8), ("visual_style", "maquete_isometrica_diurna")):
        if type(production.get(field)) is not type(expected) or production.get(field) != expected:
            errors.append(f"production: {field} deve ser {expected}")
    if production.get("presenter") is not False:
        errors.append("production: presenter deve ser false")
    voice_name = production.get("voice_name")
    if not isinstance(voice_name, str) or not voice_name.startswith("pt-BR-"):
        errors.append("production: voice_name deve indicar uma voz pt-BR")
    if job.get("status") == "ready_for_production":
        validation = job.get("editorial_validation")
        if not isinstance(validation, dict) or validation.get("passed") is not True or validation.get("errors"):
            errors.append("validation: ready_for_production exige editorial_validation.passed=true e nenhum erro")
    return list(dict.fromkeys(errors))
