import os
import json
import time
import sys
import traceback

# ================== TRATAMENTO DE ERRO FATAL ==================
def force_exit():
    print("\n" + "="*60)
    print("🔴 O SCRIPT PAROU. LEIA A MENSAGEM ACIMA.")
    print("="*60)
    input("Pressione ENTER para fechar a janela...")
    sys.exit()

print("🟢 INICIALIZANDO SAMURAI JSON V3.2 (INJEÇÃO FORÇADA)...")

# Tenta importar o Google GenAI
try:
    from google import genai
    from google.genai import types
except ImportError:
    print("\n❌ ERRO CRÍTICO: Biblioteca 'google-genai' não instalada.")
    print("👉 Solução: Abra o terminal e digite: pip install google-genai")
    force_exit()

# ================== CONFIGURAÇÕES ==================
PROJECT_ID = "project-fa298a6d-058a-420d-a29"
LOCATION = "us-central1"
MODELO_EDITOR = "gemini-2.5-pro"

VERDE = "\033[1;32m"
CIANO = "\033[1;36m"
AMARELO = "\033[1;33m"
VERMELHO = "\033[1;31m"
MAGENTA = "\033[1;35m"
RESET = "\033[0m"

# LISTA NEGRA EXPANDIDA (Conceitos Sociais)
BLACKLIST = [
    # Corpos
    "figure", "figures", "silhouette", "silhouettes", 
    "hood", "hooded", "cloak", "man", "woman", "person", "people", 
    "human", "someone", "body", "face", "eyes", "mouth",
    
    # Ações que geram gente
    "standing", "sitting", "walking", "looking", "staring", 
    "meeting", "conversation", "arguing", "talking", "gathering",
    
    # Animais
    "dog", "cat", "horse", "animal", "creature", "beast"
]

# ================== O AGENTE REFINADOR V3.2 ==================
def refinar_metadata(client, texto_historia, metadata_atual):
    prompt_sistema = (
        "YOU ARE AN ARCHITECTURAL PHOTOGRAPHER. YOU PHOTOGRAPH EMPTY SPACES.\n"
        "Your goal is to describe DEAD ENVIRONMENTS (Still Life/Landscape).\n\n"
        
        "--- ☠️ LETHAL BAN LIST (STRICT) ---\n"
        "You will be PENALIZED if you use words referring to Humans, Animals OR Social Interactions.\n"
        "FORBIDDEN: 'Figure', 'Silhouette', 'Meeting', 'Talking', 'Staring'.\n"
        "ABSOLUTELY NO LIVING BEINGS. If the text mentions a conversation, paint the EMPTY CHAIRS.\n\n"
        
        "--- 📸 GHOST TOWN PROTOCOL ---\n"
        "1. TRANSLATE ACTION TO ENVIRONMENT:\n"
        "   - 'They argued in the room' -> 'A chaotic room with overturned chairs and harsh lighting'.\n"
        "   - 'She danced' -> 'An empty ballroom floor reflecting the chandelier'.\n"
        "   - 'He looked at the mirror' -> 'A cracked mirror reflecting a dark empty wall'.\n\n"

        "--- 💡 LIGHTING ---\n"
        "A) GREY FOG: Endless mist, giant pillars, bronze table. NO HUMANS.\n"
        "B) REAL WORLD: \n"
        "   - DEFAULT: DAYTIME (Smog, dust, grey light). \n"
        "   - NIGHT: Gas lamps, deep shadows. Crimson Moon (Outdoors only).\n\n"
        
        "--- OUTPUT FORMAT ---\n"
        "Return ONLY a raw JSON object:\n"
        "{ 'cenario_principal': '...', 'iluminacao_sugerida': '...', 'estilo_artistico': '...' }"
    )

    prompt_usuario = (
        f"--- STORY CONTEXT ---\n{texto_historia[:8000]}\n\n"
        f"--- CURRENT METADATA ---\n{json.dumps(metadata_atual, ensure_ascii=False)}\n\n"
        "INSTRUCTION: DESCRIBE THE SCENE AS IF ALL LIFE VANISHED. NO HUMANS. NO ANIMALS.\n"
        "OUTPUT THE REFINED JSON:"
    )

    max_tentativas = 4 
    for tentativa in range(1, max_tentativas + 1):
        try:
            resp = client.models.generate_content(
                model=MODELO_EDITOR,
                contents=prompt_usuario,
                config=types.GenerateContentConfig(
                    system_instruction=prompt_sistema,
                    response_mime_type="application/json"
                )
            )
            
            texto_limpo = resp.text.replace("```json", "").replace("```", "").strip()
            resultado = json.loads(texto_limpo)
            
            if isinstance(resultado, list):
                resultado = resultado[0] if resultado else {}

            # --- 👮‍♂️ A POLÍCIA DO CÓDIGO ---
            texto_gerado = (str(resultado.get('cenario_principal', '')) + " " + str(resultado.get('iluminacao_sugerida', ''))).lower()
            
            termo_encontrado = None
            for proibida in BLACKLIST:
                if f" {proibida} " in f" {texto_gerado} " or f" {proibida}s " in f" {texto_gerado} " or f" {proibida}." in f" {texto_gerado} ":
                    termo_encontrado = proibida
                    break
            
            if termo_encontrado:
                print(f"   {VERMELHO}⚠️ ALERTA: IA tentou inserir '{termo_encontrado}'. Bloqueando... ({tentativa}/{max_tentativas}){RESET}")
                prompt_usuario += f"\n\nERROR: You used the forbidden word '{termo_encontrado}'. REMOVE IT. Describe the EMPTY ROOM instead."
                continue 
            
            # --- 💉 A INJEÇÃO FORÇADA (O HACK FINAL) ---
            # Aqui a gente obriga o prompt a começar com "CENÁRIO VAZIO"
            # Isso força o gerador de imagem a ignorar alucinações de pessoas.
            
            descricao_original = resultado.get('cenario_principal', '')
            estilo_original = resultado.get('estilo_artistico', '')

            resultado['cenario_principal'] = f"EMPTY SCENERY, NO HUMANS, NO CHARACTERS. {descricao_original}"
            resultado['estilo_artistico'] = f"{estilo_original} (NEGATIVE PROMPT: people, humans, face, eyes, silhouette, man, woman, animal, living beings)"

            return resultado

        except Exception as e:
            if "429" in str(e):
                time.sleep(5 * tentativa)
            else:
                print(f"{VERMELHO}Erro na IA: {e}{RESET}")
                return None
    
    # MODO DE SEGURANÇA FINAL
    print(f"   {VERMELHO}☢️ FALHA TOTAL: Forçando cenário vazio padrão.{RESET}")
    return {
        "cenario_principal": "EMPTY SCENERY, NO HUMANS. A vast, empty, and dark Victorian room. Heavy shadows, dusty furniture, peeling wallpaper. Eerie atmosphere of abandonment.",
        "iluminacao_sugerida": "Dim gas lamp light struggling against deep darkness.",
        "estilo_artistico": "Abstract Oil Painting, Heavy Impasto, Liminal Space. (NEGATIVE PROMPT: people, humans, face, eyes, silhouette, man, woman, animal)"
    }

# ================== FUNÇÕES DE ARQUIVO ==================
def carregar_json(caminho):
    try:
        with open(caminho, 'r', encoding='utf-8') as f:
            return json.load(f)
    except: return None

def salvar_json(caminho, dados):
    try:
        with open(caminho, 'w', encoding='utf-8') as f:
            json.dump(dados, f, indent=2, ensure_ascii=False)
        return True
    except: return False

def extrair_texto_do_roteiro(dados_json):
    blocos = dados_json.get('blocks', [])
    texto_completo = ""
    for b in blocos:
        texto_completo += b.get('text', '') + " "
    return texto_completo.strip()

# ================== MAIN ==================
def main():
    os.system('cls' if os.name == 'nt' else 'clear')
    print(f"{CIANO}=============================================={RESET}")
    print(f"{CIANO}   🛠️ SAMURAI METADATA REFINER V3.2{RESET}")
    print(f"{CIANO}   Módulo: INJEÇÃO FORÇADA (Hardcoded Void){RESET}")
    print(f"{CIANO}=============================================={RESET}")

    if len(sys.argv) > 1:
        pasta_alvo = " ".join(sys.argv[1:]).strip().strip('"').strip("'")
    else:
        pasta_alvo = input(f"{AMARELO}Arraste a pasta com os JSONs: {RESET}").strip().strip('"').strip("'")
    
    if not os.path.exists(pasta_alvo):
        print(f"{VERMELHO}Pasta inválida: {pasta_alvo}{RESET}"); return

    print(f"\n{AMARELO}🔌 Conectando Vertex AI...{RESET}")
    try: 
        client = genai.Client(vertexai=True, project=PROJECT_ID, location=LOCATION)
        print(f"{VERDE}✅ Conectado!{RESET}\n")
    except Exception as e: 
        print(f"{VERMELHO}Erro de conexão: {e}{RESET}"); return

    arquivos_json = []
    for root, dirs, files in os.walk(pasta_alvo):
        for file in files:
            if file.lower().endswith(".json") and "metadata" not in file: 
                arquivos_json.append(os.path.join(root, file))

    if not arquivos_json:
        print(f"{VERMELHO}Nenhum JSON encontrado.{RESET}"); return

    print(f"{AMARELO}📂 Encontrados {len(arquivos_json)} roteiros para auditar.{RESET}\n")

    contador = 0
    for caminho in arquivos_json:
        contador += 1
        nome_arq = os.path.basename(caminho)
        print(f"📄 [{contador}/{len(arquivos_json)}] Processando: {nome_arq}...")

        dados = carregar_json(caminho)
        if not dados:
            print(f"   {VERMELHO}❌ Arquivo corrompido.{RESET}"); continue

        texto_historia = extrair_texto_do_roteiro(dados)
        if len(texto_historia) < 50:
            print(f"   {AMARELO}⚠️ Texto muito curto, pulando.{RESET}"); continue

        meta_atual = dados.get('visual_metadata', {})

        print(f"   {CIANO}🧠 Reescrevendo (Modo: Injeção de Vazio)...{RESET}")
        novo_meta = refinar_metadata(client, texto_historia, meta_atual)

        if novo_meta:
            dados['visual_metadata'] = novo_meta
            if salvar_json(caminho, dados):
                print(f"   {VERDE}✅ Atualizado!{RESET}", end=" ")
                
                try:
                    resumo_luz = str(novo_meta.get('iluminacao_sugerida', '')).lower()
                    if 'fog' in resumo_luz or 'mist' in resumo_luz:
                        print(f"{CIANO}🌫️  [MUNDO DA NÉVOA]{RESET}")
                    elif 'moon' in resumo_luz or 'night' in resumo_luz:
                        print(f"{MAGENTA}🌙  [CENA DE NOITE]{RESET}")
                    else:
                        print(f"{AMARELO}☀️  [CENA DE DIA]{RESET}")
                except:
                    print(f"{CIANO}[Info OK]{RESET}")
            else:
                print(f"   {VERMELHO}❌ Erro ao salvar.{RESET}")
        else:
            print(f"   {VERMELHO}❌ IA falhou.{RESET}")

        time.sleep(1)

    print(f"\n{VERDE}🏁 Processo finalizado!{RESET}")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n{VERMELHO}🔥 ERRO FATAL:{RESET}")
        print(f"{VERMELHO}{e}{RESET}")
        traceback.print_exc()
    
    print(f"\n{VERMELHO}Pressione ENTER para sair...{RESET}")
    input()