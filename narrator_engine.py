import os
import wave
import json
import shlex
import re   
import sys 
import glob 
import importlib
import time
from datetime import datetime
from typing import List, Optional

from google import genai
from google.genai import types


# ================== CONFIGURAÇÕES VISUAIS (CORES) ==================
VERDE = "\033[1;32m"
CIANO = "\033[1;36m"
AMARELO = "\033[1;33m"
VERMELHO = "\033[1;31m"
MAGENTA = "\033[1;35m"
RESET = "\033[0m"

# ================== CONFIGURAÇÕES BÁSICAS ==================

PROJECT_ID = "project-fa298a6d-058a-420d-a29"
LOCATION = "us-central1"

# O Pro gerencia o tamanho narrativo. 
# Alvo: 750 caracteres para manter o fôlego e o peso da voz.
MAX_CHARS_IA = 950 
VOICE_NAME = "Algieba"

# Ativa a Pré-Análise com o Conselho de Diretores (Humano + Pro)
USAR_PRE_ANALISE = True


# --- CARREGAMENTO DE GLOSSÁRIOS EXTERNOS ---

# Forçar o Python a olhar a pasta onde o script está para carregar os arquivos .py
diretorio_script = os.path.dirname(os.path.abspath(__file__))

if diretorio_script not in sys.path:
    sys.path.append(diretorio_script)


# 1. Tenta carregar o Dicionário Fonético (dicionario.py)
try:
    import dicionario
    importlib.reload(dicionario)
    GLOSSARIO_NOMES = dicionario.GLOSSARIO_NOMES
    print(f"{VERDE}✅ Dicionário 'dicionario.py' carregado com sucesso: {len(GLOSSARIO_NOMES)} nomes.{RESET}")

except Exception as e:
    GLOSSARIO_NOMES = {
        "Zhou Mingrui": "Djôu Min-ruí",
        "Klein": "Cláin",
    }
    print(f"{AMARELO}⚠️ Aviso: 'dicionario.py' não encontrado. Usando fallback básico. Erro: {e}{RESET}")


# 2. Tenta carregar o Glossário de Erros do Whisper (glossario_erros.py)
try:
    import glossario_erros
    importlib.reload(glossario_erros)
    ERROS_WHISPER = glossario_erros.ERROS_WHISPER
    print(f"{VERDE}✅ Glossário de erros 'glossario_erros.py' carregado com sucesso: {len(ERROS_WHISPER)} correções.{RESET}")

except Exception as e:
    ERROS_WHISPER = {}
    print(f"{AMARELO}⚠️ Aviso: 'glossario_erros.py' não encontrado ou erro no arquivo. Erro: {e}{RESET}")


# ================== FUNÇÕES UTILITÁRIAS ==================

def natural_sort_key(s):
    return [int(text) if text.isdigit() else text.lower() for text in re.split('([0-9]+)', s)]

def salvar_wav(nome_arquivo: str, pcm_data: bytes,
               canais: int = 1, taxa: int = 24000, largura_amostra: int = 2) -> None:
    """Salva os dados PCM recebidos da API em um arquivo WAV padrão."""
    
    with wave.open(nome_arquivo, "wb") as wf:
        wf.setnchannels(canais)
        wf.setsampwidth(largura_amostra)
        wf.setframerate(taxa)
        wf.writeframes(pcm_data)


def carregar_texto(caminho: str) -> str:
    """Lê o conteúdo do arquivo TXT tentando UTF-8 e recuando para Latin-1 se falhar."""
    
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError:
        with open(caminho, "r", encoding="latin-1") as f:
            return f.read()
    except Exception:
        return ""


def limpar_texto_para_tts(texto: str) -> str:
    """
    Prepara o texto para evitar engasgos da IA com pontuação e aplica correções de erro.
    """
    
    if not texto: 
        return ""

    # --- CORREÇÃO DE ALUCINAÇÕES (Implementado) ---
    # Substitui os erros conhecidos do Whisper antes da narração.
    for erro, correto in ERROS_WHISPER.items():
        padrao = re.compile(re.escape(erro), re.IGNORECASE)
        texto = padrao.sub(correto, texto)

    # 1. Expandir abreviações para evitar pronúncias erradas
    substituicoes = {
        r"Srta\.": "Senhorita",
        r"Sr\.": "Senhor",
        r"Sra\.": "Senhora",
        r"Dr\.": "Doutor",
        r"Dra\.": "Doutora",
        r"Prof\.": "Professor",
        r"Profa\.": "Professora",
        r"V\.Exa\.": "Vossa Excelência",
        r"V\.Sa\.": "Vossa Senhoria",
        r"Cap\.": "Capitão",
        r"Ten\.": "Tenente",
        r"Cel\.": "Coronel",
        r"Av\.": "Avenida",
    }
    
    for abrev, extenso in substituicoes.items():
        texto = re.sub(abrev, extenso, texto, flags=re.IGNORECASE)

    # 2. Arrumar travessões de diálogo para garantir pausas naturais.
    texto = texto.replace("—", " — ")
    texto = re.sub(r"\s+", " ", texto)

    return texto.strip()


def quebrar_em_blocos_manual(texto: str, tamanho: int) -> List[str]:
    """
    Divide o texto em blocos menores respeitando a pontuação final.
    MANTIDO como célula de sobrevivência caso a segmentação por IA falhe.
    """
    
    if not texto:
        return []

    texto = limpar_texto_para_tts(texto)
    
    blocos = []
    
    while texto:
        if len(texto) <= tamanho:
            blocos.append(texto.strip())
            break

        corte = max(
            texto.rfind(".", 0, tamanho),
            texto.rfind("!", 0, tamanho),
            texto.rfind("?", 0, tamanho),
        )

        if corte == -1:
            corte = texto.rfind(" ", 0, tamanho)

        if corte == -1:
            corte = tamanho

        bloco = texto[:corte + 1].strip()
        blocos.append(bloco)
        texto = texto[corte + 1:].strip()

    return blocos


def extrair_audio(resp) -> bytes:
    """Extrai os bytes de áudio da resposta multimodal do Gemini."""
    
    candidatos = getattr(resp, "candidates", None) or []
    audios = []

    for cand in candidatos:
        content = getattr(cand, "content", None)
        if not content:
            continue

        parts = getattr(content, "parts", None) or []
        for p in parts:
            inline = getattr(p, "inline_data", None)
            if inline and getattr(inline, "data", None):
                audios.append(inline.data)
            elif getattr(p, "text", None):
                # Se vier texto no meio do áudio, pode ser erro
                pass

    if not audios:
        # Se não veio áudio, provavelmente foi um bloqueio ou erro silencioso
        raise RuntimeError("BLOCKED_CONTENT_OR_EMPTY: O Narrador não retornou áudio.")

    return b"".join(audios)


def _extrair_json_puro(texto: str) -> str:
    """Extrai apenas a parte do JSON de uma string de texto."""
    
    t = (texto or "").strip()
    
    if t.startswith("```"):
        t = t.strip("`").replace("json", "", 1).strip()
        
    ini = t.find("{")
    fim = t.rfind("}")
    
    if ini != -1 and fim != -1 and fim > ini:
        return t[ini:fim + 1]
        
    return t


def sanitizar_texto_automatico(client, bloco: str, nivel_seguranca: int = 1) -> str:
    """
    PROTOCOLO DE EMERGÊNCIA ESCALONADO:
    Nível 1: Mantém o estilo gótico e literário.
    Nível 2: Prioridade TOTAL em passar pelo filtro (Linguagem Neutra/Clínica).
    """
    
    if nivel_seguranca == 1:
        diretriz = (
            "Sua tarefa é agir como um cirurgião literário: faça ALTERAÇÕES MÍNIMAS.\n"
            "ESTILO: Gótico, artístico e sombrio. Use sinônimos literários para termos sensíveis."
        )
    else:
        diretriz = (
            "ALERTA DE BLOQUEIO CRÍTICO: O filtro de áudio recusou a versão anterior.\n"
            "Sua tarefa agora é NEUTRALIZAR o texto completamente.\n"
            "REGRAS: Remova qualquer palavra que possa sugerir violência, auto-flagelo ou horror.\n"
            "Substitua por termos clínicos, vagos ou puramente descritivos.\n"
            "EXEMPLO: Em vez de 'dilacerou o corpo', use 'feriu a pessoa'. Em vez de 'morte', use 'fim do evento'."
        )

    prompt_sanitizar = (
        f"Você é um editor literário especialista. O texto abaixo falhou em filtros de segurança.\n"
        f"{diretriz}\n\n"
        "REGRAS RÍGIDAS:\n"
        "1. PRESERVE a estrutura da frase. Mude apenas as palavras problemáticas.\n"
        "2. PROIBIDO: Não adicione comentários e NÃO leia notas de direção [].\n"
        "3. SAÍDA: Responda APENAS com a prosa editada.\n"
        "\n"
        "TEXTO PARA EDITAR:\n" + bloco
    )
    
    try:
        resp = client.models.generate_content(
            model="gemini-2.5-pro",
            contents=prompt_sanitizar
        )
        texto_limpo = resp.text.strip()
        texto_limpo = re.sub(r'^(Certo|Aqui está|Entendido|Com certeza).*?:\n?', '', texto_limpo, flags=re.IGNORECASE)
        texto_limpo = re.sub(r'\[.*?\]', '', texto_limpo).strip()
        return texto_limpo
    except:
        return re.sub(r'\[.*?\]', '', bloco).strip()


def pre_analisar_e_segmentar(client, texto_capitulo: str) -> dict:
    """
    CONSELHO DE DIRETORES PRO (V2 - Híbrido):
    Analisa os colchetes, impõe GRANULARIDADE e gera METADADOS VISUAIS.
    """
    
    instrucoes = (
        "Você é o Diretor de Roteiro Master especializado em fantasia épica sombria.\n"
        "Sua missão é dupla: Definir a Direção de Arte Visual e segmentar o texto para narração.\n\n"
        
        "--- PASSO 1: ANÁLISE VISUAL (O OLHO DO DIRETOR) ---\n"
        "Antes de segmentar, analise o capítulo inteiro e preencha o objeto 'visual_metadata'.\n"
        "Descreva o cenário principal, a iluminação (ex: 'luz de velas', 'nevoeiro') e o estilo artístico sugerido.\n"
        "Isso servirá de guia para o ilustrador, não para o narrador.\n\n"
        
        "--- PASSO 2: SEGMENTAÇÃO DE ÁUDIO (A VOZ) ---\n"
        "Use as regras de sempre: Max 900 chars, Granularidade alta, Sem colchetes no texto final.\n\n"

        "⚠️ REGRA DE OURO (O BLOCÃO DO TÍTULO):\n"
        "1. O PRIMEIRO BLOCO (idx: 1) DEVE conter APENAS o cabeçalho completo.\n"
        "   - Conteúdo: Nome do Livro + Número do Capítulo + Subtítulo.\n"
        "   - Mood: Use a emoção do capítulo mas adicione '(Pausado)'.\n"
        "   - PROIBIDO adicionar a primeira frase da história neste bloco.\n\n"
        "⚠️ REGRAS ABSOLUTAS DE SEGMENTAÇÃO (NÃO VIOLAR):\n"
        "2. LIMITE RÍGIDO DE CARACTERES: Cada bloco DEVE ter no máximo 900 caracteres.\n"
        "3. INTEGRIDADE RÍTMICA: Não corte no meio de uma frase. Use pontos finais como âncoras.\n"
        "4. DIREÇÃO ARTÍSTICA: Identifique momentos de Reis, Generais ou Sadismo (ex: Alfred).\n"
        "   - Use 'mood: monárquico' ou 'impacto' e peça um tom 'pesado e cruel' nas notes.\n"
        "5. LIMPEZA TOTAL: Remova TODOS os colchetes [] do campo 'text'. Deixe apenas a prosa pura.\n"
        "6. TRANSIÇÕES: O final de um bloco deve preparar o clima para o próximo.\n"
        "7. 🛑 REGRA DE OURO DA ATUAÇÃO (GRANULARIDADE): 🛑\n"
        "   - SEPARAÇÃO OBRIGATÓRIA: Separe a fala do personagem da narração.\n"
        "   - Motivo: O narrador NÃO PODE herdar o 'mood' do personagem (ex: o narrador não pode gritar 'disse ele').\n"
        "   - ERRADO: {'text': '[shouting] MORRA! — gritou o monstro.', 'mood': 'Gutural'}\n"
        "   - CERTO:  {'text': '[shouting] MORRA!', 'mood': 'Gutural'}, {'text': '— gritou o monstro.', 'mood': 'Neutro'}\n"
        "   - Crie um novo bloco sempre que sair de um diálogo para a narração.\n"
        "   - Crie um NOVO bloco IMEDIATAMENTE sempre que:\n"
        "     a) O personagem que fala mudar (ex: de Audrey para Alger).\n"
        "     b) O tom mudar (ex: de um pensamento 'tenso' para uma fala 'alegre').\n"
        "     c) A emoção mudar drasticamente dentro da mesma cena.\n"
        "   - PREFERÊNCIA TOTAL por blocos curtos e monotemáticos em vez de parágrafos longos misturados.\n"
        "⚠️ REGRAS CRÍTICAS DE SEGMENTAÇÃO (V5.13):\n"
        "8. 👑 O ARAUTO (CABEÇALHO OBRIGATÓRIO): 👑\n"
        "   - O Bloco 1 DEVE conter TODO o cabeçalho: Nome do Livro + Capítulo + SUBTÍTULO.\n"
        "   - Exemplo: 'Distrito Alfa. Capítulo 7: Julgamento.' ou 'Distrito Alfa. Cap 0: Onde os Fracos Não Tem Vez.'\n"
        "9. O CORPO DA HISTÓRIA (Bloco 2+):\n"
        "   - A narração da cena começa APENAS no Bloco 2.\n"
        "10. 🛑 REGRA DE PÂNICO E GRITOS (CRÍTICO): 🛑\n"
        "   - Se o personagem estiver GRITANDO, em pânico ou em combate mortal:\n"
        "   - INJETE a tag '[shouting]' antes da fala.\n"
        "   - Exemplo: '[shouting] ELES VÃO NOS MATAR! CORRAM!'\n"
        "   - Use SOMENTE para momentos de clímax extremo.\n"
        "11. 👻 REGRA DE VOZES SOBRENATURAIS E GUTURAIS: 👻\n"
        "   - Se a voz for descrita como 'gutural', 'monstruosa', 'sussurro maligno' ou 'distorcida':\n"
        "   - Defina o campo 'mood' como: 'Gutural', 'Sussurro Maligno' ou 'Sombrio Profundo'.\n"
        "   - No campo 'notes', escreva explicitamente: 'Voz muito grave, lenta, rasgada e assustadora'.\n"
        "   - NÃO use a tag [shouting] aqui, pois o monstro fala baixo e perigoso.\n\n"
        
        "Formato EXATO de saída (JSON puro):\n"
        "{\n"
        '  "visual_metadata": {\n'
        '    "cenario_principal": "Descrição rica do ambiente (ex: Taverna suja, beco com neblina).",\n'
        '    "iluminacao_sugerida": "Tipo de luz (ex: Luz do dia fria, Lâmpadas a gás, Escuridão total).",\n'
        '    "estilo_artistico": "Ex: Impasto pesado, cores dessaturadas, foco em silhuetas, ambientes e paisagens em angulos criativos."\n'
        '  },\n'
       '  "blocks": [\n'
        '    {"idx": 1, "text": "Distrito Alfa. Capítulo 7.", "mood": "Sombrio (Pausado)", "notes": "Cabeçalho isolado obrigatório."},\n'
        '    {"idx": 2, "text": "Baltazar ouviu a voz...", "mood": "Sussurro Maligno", "notes": "Voz gutural/sobrenatural (Regra do Monstro)."},\n'
        '    {"idx": 3, "text": "A voz surgiu rente ao ouvido.", "mood": "Tenso", "notes": "Narração descritiva separada da fala."},\n'
        '    {"idx": 4, "text": "— Você é patético.", "mood": "Desprezo Frio", "notes": "Voz fria, arrogante e sádica (Liberdade Criativa)."},\n'
        '    {"idx": 5, "text": "[shouting] É MENTIRA!", "mood": "Pânico", "notes": "Grito com a tag [shouting] obrigatória."},\n'
        '    {"idx": 6, "text": "— urrou ele, balançando a cabeça.", "mood": "Melancólico", "notes": "Narração da ação (Retomada Neutra pós-grito)."},\n'
        '    {"idx": 7, "text": "Talvez não haja saída...", "mood": "Resignação", "notes": "Pensamento interno ou tristeza profunda."},\n'
        '    {"idx": 8, "text": "A luz do sol rompeu as nuvens!", "mood": "Triunfante", "notes": "Exemplo de Esperança/Alegria."}\n'
        '  ]\n'
        "}\n\n"
        "CAPÍTULO PARA SEGMENTAÇÃO:\n" + texto_capitulo
    )

    for tentativa in range(1, 4):
        try:
            resp = client.models.generate_content(
                model="gemini-2.5-pro",
                contents=instrucoes,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json"
                )
            )
            saida = _extrair_json_puro(getattr(resp, "text", "") or "")
            return json.loads(saida)
            
        except Exception as e:
            if tentativa == 3:
                raise e
            print(f"   {AMARELO}⚠️ Falha na Segmentação Pro. Tentando novamente...{RESET}")
            time.sleep(2)
# ================== LÓGICA DE PROCESSAMENTO ==================

def processar_arquivo_individual(client, nome_txt, pausa_tempo):
    nome_txt = nome_txt.strip().strip('"').strip("'")
    if not os.path.exists(nome_txt): 
        return

    texto_capitulo = carregar_texto(nome_txt)
    if not texto_capitulo or not texto_capitulo.strip():
        print(f"{AMARELO}⚠️ Arquivo vazio ignorado: {os.path.basename(nome_txt)}{RESET}")
        return

    texto_capitulo = limpar_texto_para_tts(texto_capitulo)
    base = os.path.splitext(nome_txt)[0]
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = f"{base}_out_{run_id}"
    os.makedirs(out_dir, exist_ok=True)

    print(f"\n{CIANO}=================================================={RESET}")
    print(f"{CIANO}📄 INICIANDO ARQUIVO: {os.path.basename(base)}{RESET}")
    print(f"{AMARELO}🧠 Sintetizando emoções humanas ao narrador (criando roteiro)...{RESET}")
    print(f"{AMARELO}🧠 Simulando pausas de respiração (humanizando narrador)...{RESET}")
    
    try:
        # 1. IA Pro gera o roteiro
        dados_gerados = pre_analisar_e_segmentar(client, texto_capitulo)
        blocos_brutos = dados_gerados.get("blocks", [])
        
        # 2. SEGURO DE VIDA: Verifica se algum bloco estourou o limite e divide se necessário
        blocos = []
        for b in blocos_brutos:
            texto_b = b.get("text", "")
            if len(texto_b) > 950: # Limite de segurança técnica
                print(f"   {AMARELO}🛡️ Bloco {b.get('idx')} excedeu o limite. Aplicando divisão de emergência...{RESET}")
                sub_textos = quebrar_em_blocos_manual(texto_b, 800)
                for i, trecho in enumerate(sub_textos):
                    blocos.append({
                        "idx": b.get("idx"),
                        "text": trecho,
                        "mood": b.get("mood", "sombrio"),
                        "notes": f"{b.get('notes')} (Parte {i+1} - Divisão de Emergência)"
                    })
            else:
                blocos.append(b)
        
        json_path = os.path.join(out_dir, os.path.basename(base) + "_roteiro.json")
        with open(json_path, "w", encoding="utf-8") as f:
            # Prepara o objeto final preservando o metadata visual se ele existir
            objeto_final = {"blocks": blocos}
            if "visual_metadata" in dados_gerados:
                objeto_final["visual_metadata"] = dados_gerados["visual_metadata"]
            
            json.dump(objeto_final, f, ensure_ascii=False, indent=2)
            
        print(f"{VERDE}✅ Roteiro definido: {len(blocos)} blocos de alto impacto.{RESET}")
        
    except Exception as e:
        print(f"{AMARELO}⚠️ Falha na análise inteligente ({e}). Usando modo clássico.{RESET}")
        texto_limpo_fb = re.sub(r'\[.*?\]', '', texto_capitulo).strip()
        texto_blocos = quebrar_em_blocos_manual(texto_limpo_fb, 750)
        blocos = [{"idx": i+1, "text": b, "mood": "sombrio", "notes": "Direção manual."} for i, b in enumerate(texto_blocos)]

    prefixo = os.path.join(out_dir, os.path.basename(base) + "_parte")

    # 3. Loop de Áudio OTIMIZADO (COM PROTEÇÃO CONTRA 429)
    MAX_RETRIES = 5 # Tenta até 5 vezes se for erro de cota

    for idx, bloco_data in enumerate(blocos, start=1):
        bloco_texto = bloco_data.get("text", "")
        mood = bloco_data.get("mood", "sombrio")
        notes = bloco_data.get("notes", "")
        bloco_texto_limpo = re.sub(r'\[.*?\]', '', bloco_texto).strip()
        
        if not bloco_texto_limpo: continue

        # Log simples e direto
        print(f"{CIANO}🎙️ Bloco {idx}/{len(blocos)} | 🎭 Atuação: {mood.upper()} | 📝 {len(bloco_texto_limpo)} chars...{RESET}")

        nomes_no_bloco = [n for n in GLOSSARIO_NOMES.keys() if n.lower() in bloco_texto_limpo.lower()]
        texto_glossario = ""
        if nomes_no_bloco:
            texto_glossario = "\n🛑 [MANDATORY PRONUNCIATION RULES] 🛑\n"
            for n in nomes_no_bloco:
                texto_glossario += f"--> When you see '{n}', SAY '{GLOSSARIO_NOMES[n]}'\n"
            texto_glossario += "🛑 [END OF RULES] 🛑\n\n"

        texto_para_ler = bloco_texto_limpo
        
        # === LOOP DE PERSISTÊNCIA E SEGURANÇA ===
        for tentativa in range(1, MAX_RETRIES + 1): 
            try:
                prompt = (
                    "NARRAÇÃO PROFISSIONAL DE AUDIOBOOK CINEMATOGRÁFICO.\n"
                    "Leia com voz masculina, grave, autoritária e firme.\n"
                    "ENTONAÇÃO: Falling Pitch (descendente) em pontos finais.\n"
                    f"DIREÇÃO: mood={mood}. SUBTEXTO: {notes}\n"
                    + texto_glossario + 
                    "TEXTO A SER LIDO:\n" + texto_para_ler
                )

                response = client.models.generate_content(
                    model="gemini-2.5-flash-preview-tts",
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE_NAME)
                            )
                        ),
                    ),
                )
                
                audio_pcm = extrair_audio(response)
                salvar_wav(f"{prefixo}_{idx:02d}.wav", audio_pcm)
                break # SUCESSO! Sai do loop de retries
                
            except Exception as e:
                erro_str = str(e)

                # =================================================================
                # CASO 1: ERRO DE ENGARRAFAMENTO (429/503) -> ESPERAR E REPETIR
                # =================================================================
                if "429" in erro_str or "RESOURCE_EXHAUSTED" in erro_str or "502" in erro_str or "503" in erro_str:
                    tempo_espera = 30 * tentativa # 30s, 60s, 90s...
                    print(f"   {AMARELO}⏳ Tráfego intenso (Erro 429). O Google pediu pausa.{RESET}")
                    print(f"   {AMARELO}   -> Respirando por {tempo_espera} segundos antes de tentar de novo...{RESET}")
                    time.sleep(tempo_espera)
                    continue # Volta e tenta de novo SEM SANITIZAR

                # =================================================================
                # CASO 2: CENSURA REAL (BLOCKED/SAFETY) -> SANITIZAR
                # =================================================================
                elif "BLOCKED" in erro_str or "SAFETY" in erro_str:
                    print(f"   {VERMELHO}🛡️ Conteúdo BLOQUEADO por segurança. Ativando Sanitizador...{RESET}")
                    
                    if tentativa < MAX_RETRIES - 1:
                        # Nível 1: Edição Artística
                        texto_para_ler = sanitizar_texto_automatico(client, bloco_texto_limpo, nivel_seguranca=1)
                    else:
                        # Nível 2: Edição Nuclear (Último recurso)
                        texto_para_ler = sanitizar_texto_automatico(client, bloco_texto_limpo, nivel_seguranca=2)
                    
                    time.sleep(2)
                    continue

                # =================================================================
                # CASO 3: OUTROS ERROS
                # =================================================================
                else:
                    print(f"   {VERMELHO}⚠️ Erro desconhecido na tentativa {tentativa}: {e}{RESET}")
                    if tentativa == MAX_RETRIES:
                        print(f"   {VERMELHO}❌ Bloco ignorado após 5 falhas.{RESET}")
                    time.sleep(2)

        # === AQUI APLICAMOS A PAUSA VARIÁVEL ===
        if pausa_tempo >= 5:
            print(f"{CIANO}   ...modo seguro: respirando {pausa_tempo}s (Limite RPM)...{RESET}")
        time.sleep(pausa_tempo)

    print(f"\n{VERDE}✅ Finalizado com sucesso: {os.path.basename(base)}{RESET}")
    print(f"{CIANO}--------------------------------------------------{RESET}")

    # === [NOVO] PAUSA OBRIGATÓRIA ENTRE CAPÍTULOS ===
    print(f"{AMARELO}☕ Pausa tática de 60 segundos entre capítulos...{RESET}")
    time.sleep(60)


# ================== FUNÇÃO PRINCIPAL ==================

def resolver_lista_arquivos(entradas: List[str]) -> List[str]:
    """
    Versão V5.3 - BLINDADA CONTRA ESPAÇOS EM CAMINHOS
    """
    lista_final = []
    print(f"{CIANO}🔍 Escaneando diretórios...{RESET}")

    # 1. Cria uma lista de candidatos. 
    # Adiciona os itens individuais E TAMBÉM a string inteira (caso o terminal tenha quebrado um caminho com espaço)
    candidatos = []
    
    # Opção A: Tenta os pedaços separados (caso sejam vários arquivos)
    for e in entradas:
        limpo = e.strip().strip('"').strip("'")
        if limpo: candidatos.append(limpo)
        
    # Opção B: Tenta o caminho inteiro junto (Salva vidas quando a pasta é "Distrito Alpha")
    caminho_junto = " ".join(entradas).strip().strip('"').strip("'")
    if caminho_junto:
        candidatos.append(caminho_junto)

    # Remove duplicatas para não processar duas vezes
    candidatos = list(set(candidatos))
    encontrou_algo = False

    for item in candidatos:
        # Se o item não existe, pula (evita erros com pedaços quebrados do split)
        if not os.path.exists(item):
            continue

        encontrou_algo = True
        
        # CASO 1: É DIRETÓRIO (Busca Recursiva)
        if os.path.isdir(item):
            print(f"   📂 Entrando na pasta: {os.path.basename(item)}")
            for root, dirs, files in os.walk(item):
                for file in files:
                    if file.lower().endswith(".txt"):
                        lista_final.append(os.path.join(root, file))
        
        # CASO 2: É ARQUIVO .TXT
        elif os.path.isfile(item) and item.lower().endswith(".txt"):
            lista_final.append(item)

    # Limpeza final e ordenação
    lista_final = list(set(lista_final))
    lista_final.sort(key=natural_sort_key)
    
    qtd = len(lista_final)
    if qtd > 0:
        print(f"   ✅ Encontrados {qtd} arquivos .txt prontos.")
    else:
        # Só mostra erro se realmente não achou nada em nenhuma das tentativas
        print(f"   ❌ Nenhum arquivo encontrado.")
        if not encontrou_algo:
             print(f"   (Dica: O script tentou ler: '{caminho_junto}')")

    return lista_final


def main() -> None:
    """Ponto de entrada do script SamuraiTTS."""
    
    client = genai.Client(
        vertexai=True,
        project=PROJECT_ID,
        location=LOCATION,
    )

    print(f"{CIANO}=========================================={RESET}")
    print(f"{CIANO}       Samur.AI TTS - Mar.IA (V5.2 - Selector){RESET}")
    print(f"{CIANO}==========================================\n{RESET}")

    # === MENU DE VELOCIDADE (NOVO) ===
    pausa_escolhida = 8 # Padrão seguro
    
    print(f"{AMARELO}⚙️ SELECIONE O MODO DE VELOCIDADE:{RESET}")
    print(f"{VERDE}   [1] 🐇 MODO RÁPIDO (Pausa 2s){RESET}")
    print(f"       -> Bom para testes unitários ou se sua cota for alta.")
    print(f"       -> RISCO: Pode gerar Erro 429 se rodar muitos arquivos.\n")
    
    print(f"{VERDE}   [2] 🐢 MODO SEGURO (Pausa 8s){RESET} {MAGENTA}[RECOMENDADO]{RESET}")
    print(f"       -> Bom para deixar rodando a noite toda.")
    print(f"       -> SEGURANÇA: Respeita o limite de 10 RPM do Google.\n")
    
    try:
        resp_modo = input(f"{CIANO}   > Digite 1 ou 2 (Padrão: 2): {RESET}").strip()
        if resp_modo == "1":
            pausa_escolhida = 2
            print(f"\n{VERMELHO}🚀 MODO RÁPIDO ATIVADO! Segure-se!{RESET}")
        else:
            pausa_escolhida = 8
            print(f"\n{VERDE}🛡️ MODO SEGURO ATIVADO. Devagar e sempre.{RESET}")
    except:
        print(f"\n{VERDE}🛡️ Entrada inválida. Usando MODO SEGURO.{RESET}")

    print("\n")
    # =================================

    arquivos_para_processar = []

    if len(sys.argv) > 1:
        print(f"{VERDE}🚀 Modo automático iniciado via linha de comando.{RESET}")
        arquivos_para_processar = resolver_lista_arquivos(sys.argv[1:])
    else:
        while True:
            print(f"\n{AMARELO}👉 O que fazer agora:{RESET}")
            print("   1. Arraste arquivos ou pastas de texto para cá.")
            try:
                raw_input = input(f"   {AMARELO}(Ou ENTER p/ sair): {RESET}").strip()
            except EOFError:
                break
            
            if not raw_input: return

            raw_input = re.sub(r'(\.txt)(?=[a-zA-Z]:)', r'\1 ', raw_input, flags=re.IGNORECASE)

            try:
                entradas_iniciais = shlex.split(raw_input, posix=False)
            except ValueError:
                entradas_iniciais = [raw_input]

            arquivos_para_processar = resolver_lista_arquivos(entradas_iniciais)
            break 
    
    if arquivos_para_processar:
        print(f"\n{CIANO}📋 FILA DE PRODUÇÃO ORGANIZADA:{RESET}")
        for i, arq in enumerate(arquivos_para_processar, 1):
            nome = os.path.basename(arq)
            print(f"   {i:02d}. {nome}")
        
        print(f"\n{AMARELO}⏳ Iniciando processamento em 3 segundos...{RESET}")
        time.sleep(3) 

        for arq in arquivos_para_processar:
            # Passamos a pausa escolhida para a função
            processar_arquivo_individual(client, arq, pausa_escolhida)

        print(f"\n{VERDE}🏁 TODAS AS TAREFAS CONCLUÍDAS!{RESET}")
        time.sleep(2)

if __name__ == "__main__":
    main()