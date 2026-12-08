import json
import os
import random
import time
from datetime import datetime, timedelta, timezone

FUSO_BR = timezone(timedelta(hours=-3))

# =====================================================================
# CONFIGURAÇÃO DO HISTÓRICO
# =====================================================================
DIAS_HISTORICO = 90               # 90 dias de histórico a ser gerado
INTERVALO_CICLO = 30              # 30 segundos entre cada ciclo
PASTA_SAIDA = "historico_3meses02"  # pasta onde os arquivos serão gerados

# False = gera 24h/dia (equipamentos livres de madrugada, ~820 MB/semana)
# True  = gera apenas das 08h às 20h (~415 MB/semana)
APENAS_HORARIO_ABERTO = True


# =====================================================================
# PARÂMETROS DA SIMULAÇÃO (mesmo modelo do tempo real)
# =====================================================================
HORA_ABERTURA = 8                # 8h de abertura
HORA_FECHAMENTO = 22              # 20h de fechamento

DIAS_SEMANA_POR_ALUNO = (2, 4)    # 2 a 5 dias fixos na semana
EXERCICIOS_POR_TREINO = (3, 4)    # 3 a 5 exercícios por treino diário
DURACAO_EXERCICIO = (5, 8)       # 10 a 20 ciclos (3m30s a 5m) de duração do exercício
DESCANSO_CICLOS = (1, 1)          # 1 a 3 ciclos (30s a 1m30s) de pausa

UNIDADES = {
    "pinheiros": 0.90,
    # "moema": 0.80,
    "centro": 0.70,
    "paulista": 0.60,
    # "campinas": 0.20,
    "santo_andre": 0.15,
    # "guarulhos": 0.10,
}

EQUIPAMENTOS = {
    "esteira":           {"qtd": 8, "popularidade": 0.90},
    "leg_press":         {"qtd": 3, "popularidade": 0.83},
    "supino_reto":       {"qtd": 4, "popularidade": 0.72},
    "cadeira_extensora": {"qtd": 3, "popularidade": 0.66},
    "puxada_alta":       {"qtd": 3, "popularidade": 0.62},
    "smith":             {"qtd": 3, "popularidade": 0.45},
    "bicicleta":         {"qtd": 5, "popularidade": 0.40},
    "eliptico":          {"qtd": 4, "popularidade": 0.35},
}

ATIVIDADES = {
    "musculacao": 0.60,
    "bicicleta": 0.70,
    "eliptico": 0.72,
    "esteira": 0.80,
}

ALUNOS_MAX_POR_UNIDADE = 18       # 45 alunos por unidade (simulação de 6 unidades = 270 alunos)
PROB_INICIAR_TREINO = 0.055      # 0,0025 (2,5%) de chance de um aluno iniciar um treino por ciclo, espalha os treinos entre 08h e 20h (1.440 ciclos/dia)
DURACAO_USO_EQUIP = (2, 3)        # 2 a 4 ciclos (1 a 2 minutos) de uso do equipamento
PROB_INICIO_USO = 0.50            # 50% de chance de iniciar o uso do equipamento por ciclo, multiplicado pela popularidade do equipamento

PROB_ANOMALIA_ALUNO = 0.018        # 5% de chance de gerar anomalia (bpm, spo2 ou temperatura) por treino
DURACAO_ANOMALIA = (1, 2)         # 1 a 2 ciclos (30s a 1m) de duração da anomalia
PROB_SENSOR_OFFLINE = 0.015        # 1% de chance do sensor ficar offline por 2 a 5 ciclos (1m a 2m30s)
PROB_ANEL_OFFLINE = 0.01          # 1% de chance do anel ficar offline por 2 a 5 ciclos (1m a 2m30s)
DURACAO_OFFLINE = (1, 2)          # 2 a 5 ciclos (1m a 2m30s) de duração do sensor/anel offline


# =====================================================================
# EQUIPAMENTOS (HC-SR04)
# =====================================================================
def criar_equipamentos():
    lista = []
    for unidade, pop_unidade in UNIDADES.items():
        for tipo, cfg in EQUIPAMENTOS.items():
            for numero in range(1, cfg["qtd"] + 1):
                distancia_livre = random.uniform(150, 250)
                lista.append({
                    "unidade": unidade,
                    "tipo": tipo,
                    "equipamento_id": f"{unidade}-{tipo}-{numero:02d}",
                    "popularidade": pop_unidade * cfg["popularidade"],
                    "em_uso": False,
                    "ciclos_restantes": 0,
                    "distancia_livre": distancia_livre,
                    "distancia_uso": random.uniform(30, 70),
                    "distancia_atual": distancia_livre,
                    "offline_restante": 0,
                })
    return lista


def academia_aberta(agora):
    return HORA_ABERTURA <= agora.hour < HORA_FECHAMENTO


def atualizar_equipamento(eq, aberta, ts_str):
    if not aberta:
        eq["em_uso"] = False
        eq["ciclos_restantes"] = 0
    elif eq["em_uso"]:
        eq["ciclos_restantes"] -= 1
        if eq["ciclos_restantes"] <= 0:
            eq["em_uso"] = False
    elif random.random() < PROB_INICIO_USO * eq["popularidade"]:
        eq["em_uso"] = True
        eq["ciclos_restantes"] = random.randint(*DURACAO_USO_EQUIP)

    alvo = eq["distancia_uso"] if eq["em_uso"] else eq["distancia_livre"]
    eq["distancia_atual"] += (alvo - eq["distancia_atual"]) * 0.6 + random.uniform(-1.5, 1.5)
    eq["distancia_atual"] = max(2.0, min(400.0, eq["distancia_atual"]))

    if eq["offline_restante"] > 0:
        eq["offline_restante"] -= 1
    elif random.random() < PROB_SENSOR_OFFLINE:
        eq["offline_restante"] = random.randint(*DURACAO_OFFLINE)

    online = eq["offline_restante"] == 0
    payload = {
        "unidade": eq["unidade"],
        "equipamento_id": eq["equipamento_id"],
        "tipo": eq["tipo"],
        "sensor": "HC-SR04",
        "sensor_status": "online" if online else "offline",
        "timestamp": ts_str,
    }
    if online:
        payload["distancia_cm"] = round(eq["distancia_atual"], 1)
    return payload


# =====================================================================
# ALUNOS (Smart Ring PPG + NTC)
# =====================================================================
def criar_alunos():
    lista = []
    numero = 0
    for unidade, pop in UNIDADES.items():
        for _ in range(round(ALUNOS_MAX_POR_UNIDADE * pop)):
            numero += 1
            idade = random.randint(18, 60)
            lista.append({
                "unidade": unidade,
                "numero": numero,
                "aluno_id": f"A{numero:04d}",
                "anel_id": f"ring-{numero:04d}",
                "dias_treino": set(random.sample(range(7), random.randint(*DIAS_SEMANA_POR_ALUNO))),
                "ultimo_dia_treino": None,
                "exercicios_restantes": 0,
                "descanso_restante": 0,
                "fc_max": 220 - idade,
                "fc_repouso": random.randint(55, 80),
                "treinando": False,
                "ciclos_restantes": 0,
                "duracao_total": 0,
                "contador_treinos": 0,
                "treino_id": 0,
                "atividade": None,
                "intensidade_base": 0.6,
                "intensidade": 0.6,
                "bpm": 70.0,
                "spo2": 98.0,
                "temp": 36.5,
                "anomalia_restante": 0,
                "anomalia_tipo": None,
                "offline_restante": 0,
            })
    return lista


def iniciar_proximo_exercicio(a):
    opcoes = [atv for atv in ATIVIDADES if atv != a["atividade"]]
    a["atividade"] = random.choice(opcoes)
    a["duracao_total"] = random.randint(*DURACAO_EXERCICIO)
    a["ciclos_restantes"] = a["duracao_total"]
    a["intensidade_base"] = ATIVIDADES[a["atividade"]] + random.uniform(-0.1, 0.1)
    a["intensidade"] = 0.4


def iniciar_treino_diario(a, hoje):
    a["treinando"] = True
    a["ultimo_dia_treino"] = hoje
    a["contador_treinos"] += 1
    a["treino_id"] = a["numero"] * 1000 + a["contador_treinos"]
    a["exercicios_restantes"] = random.randint(*EXERCICIOS_POR_TREINO)
    a["descanso_restante"] = 0
    a["bpm"] = a["fc_repouso"] + random.uniform(0, 10)
    a["spo2"] = random.uniform(97, 99)
    a["temp"] = random.uniform(36.2, 36.8)
    iniciar_proximo_exercicio(a)


def atualizar_aluno(a, agora, aberta, hoje, ts_str):
    if not aberta:
        if a["treinando"]:
            a["treinando"] = False
            a["anomalia_restante"] = 0
        return None

    if not a["treinando"]:
        pode_treinar = (agora.weekday() in a["dias_treino"]) and (a["ultimo_dia_treino"] != hoje)
        if pode_treinar and random.random() < PROB_INICIAR_TREINO:
            iniciar_treino_diario(a, hoje)
        else:
            return None

    em_descanso = a["descanso_restante"] > 0
    if em_descanso:
        fator = 0.25
    else:
        progresso = 1 - a["ciclos_restantes"] / a["duracao_total"]
        if progresso < 0.10:
            fator = 0.5
        elif progresso > 0.90:
            fator = 0.4
        else:
            a["intensidade"] += random.uniform(-0.03, 0.03)
            a["intensidade"] = max(a["intensidade_base"] - 0.15,
                                   min(a["intensidade_base"] + 0.15, a["intensidade"]))
            fator = a["intensidade"]

    bpm_alvo = a["fc_repouso"] + (a["fc_max"] - a["fc_repouso"]) * fator
    a["bpm"] += (bpm_alvo - a["bpm"]) * 0.15 + random.uniform(-2, 2)
    a["bpm"] = max(50.0, min(175.0, a["bpm"]))

    temp_alvo = 36.6 + 1.0 * fator
    a["temp"] += (temp_alvo - a["temp"]) * 0.03 + random.uniform(-0.03, 0.03)
    a["temp"] = max(36.0, min(37.8, a["temp"]))

    spo2_alvo = 98 - 2 * fator
    a["spo2"] += (spo2_alvo - a["spo2"]) * 0.2 + random.uniform(-0.3, 0.3)
    a["spo2"] = max(94.0, min(100.0, a["spo2"]))

    bpm_pub, temp_pub, spo2_pub = a["bpm"], a["temp"], a["spo2"]
    if a["anomalia_restante"] == 0 and random.random() < PROB_ANOMALIA_ALUNO:
        a["anomalia_tipo"] = random.choice(["temperatura", "bpm", "spo2"])
        a["anomalia_restante"] = random.randint(*DURACAO_ANOMALIA)
    if a["anomalia_restante"] > 0:
        if a["anomalia_tipo"] == "temperatura":
            temp_pub = random.uniform(38.0, 39.2)
        elif a["anomalia_tipo"] == "bpm":
            bpm_pub = random.uniform(181, 200)
        else:
            spo2_pub = random.uniform(86, 91)
        a["anomalia_restante"] -= 1

    if a["offline_restante"] > 0:
        a["offline_restante"] -= 1
    elif random.random() < PROB_ANEL_OFFLINE:
        a["offline_restante"] = random.randint(DURACAO_OFFLINE[0] // 2, DURACAO_OFFLINE[1] // 2)

    online = a["offline_restante"] == 0
    payload = {
        "unidade": a["unidade"],
        "aluno_id": a["aluno_id"],
        "anel_id": a["anel_id"],
        "sensor_status": "online" if online else "offline",
        "treino_id": a["treino_id"],
        "atividade": a["atividade"],
        "timestamp": ts_str,
    }
    if online:
        payload["bpm"] = int(round(bpm_pub))
        payload["spo2"] = int(round(spo2_pub))
        payload["temperatura_c"] = round(temp_pub, 2)

    if em_descanso:
        a["descanso_restante"] -= 1
        if a["descanso_restante"] == 0:
            iniciar_proximo_exercicio(a)
    else:
        a["ciclos_restantes"] -= 1
        if a["ciclos_restantes"] <= 0:
            a["exercicios_restantes"] -= 1
            if a["exercicios_restantes"] > 0:
                a["descanso_restante"] = random.randint(*DESCANSO_CICLOS)
            else:
                a["treinando"] = False
                a["anomalia_restante"] = 0

    return payload


# =====================================================================
# GERAÇÃO DOS ARQUIVOS SEMANAIS (STREAMING EM ARRAY JSON)
# =====================================================================
def gerar_historico():
    os.makedirs(PASTA_SAIDA, exist_ok=True)
    equipamentos = criar_equipamentos()
    alunos = criar_alunos()

    fim = datetime.now(FUSO_BR).replace(second=0, microsecond=0)
    inicio = (fim - timedelta(days=DIAS_HISTORICO)).replace(hour=0, minute=0, second=0, microsecond=0)
    passo = timedelta(seconds=INTERVALO_CICLO)

    print(f"Iniciando geração de {DIAS_HISTORICO} dias ({inicio.date()} até {fim.date()})")
    print(f"Sensores: {len(equipamentos)} equipamentos | {len(alunos)} alunos")
    print(f"Pasta de saída: ./{PASTA_SAIDA}/\n")

    t0 = time.time()
    agora = inicio
    semana_atual = None
    arquivo = None
    caminho_atual = ""
    primeiro_item = True
    registros_semana = 0
    total_registros = 0

    def fechar_arquivo():
        nonlocal arquivo, registros_semana
        if arquivo is not None:
            arquivo.write("\n]\n")
            arquivo.close()
            tamanho_mb = os.path.getsize(caminho_atual) / (1024 * 1024)
            print(f"[OK] {os.path.basename(caminho_atual)} -> "
                  f"{registros_semana:,} registros | {tamanho_mb:.1f} MB")
            arquivo = None
            registros_semana = 0

    def abrir_arquivo(num_semana, data_ini_sem):
        nonlocal arquivo, caminho_atual, primeiro_item
        data_fim_sem = min(data_ini_sem + timedelta(days=6), fim.date())
        nome = f"semana_{num_semana:02d}_{data_ini_sem}_a_{data_fim_sem}.json"
        caminho_atual = os.path.join(PASTA_SAIDA, nome)
        arquivo = open(caminho_atual, "w", encoding="utf-8", buffering=1024 * 1024)
        arquivo.write("[\n")
        primeiro_item = True

    try:
        while agora <= fim:
            aberta = academia_aberta(agora)
            if APENAS_HORARIO_ABERTO and not aberta:
                agora += passo
                continue

            hoje = agora.date()
            num_semana = (hoje - inicio.date()).days // 7 + 1

            if num_semana != semana_atual:
                fechar_arquivo()
                semana_atual = num_semana
                data_ini_sem = inicio.date() + timedelta(days=(num_semana - 1) * 7)
                abrir_arquivo(num_semana, data_ini_sem)

            ts_str = agora.isoformat(timespec="seconds")

            # Equipamentos
            for eq in equipamentos:
                payload = atualizar_equipamento(eq, aberta, ts_str)
                linha = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                arquivo.write(linha if primeiro_item else ",\n" + linha)
                primeiro_item = False
                registros_semana += 1
                total_registros += 1

            # Alunos
            for a in alunos:
                payload = atualizar_aluno(a, agora, aberta, hoje, ts_str)
                if payload is not None:
                    linha = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                    arquivo.write(linha if primeiro_item else ",\n" + linha)
                    primeiro_item = False
                    registros_semana += 1
                    total_registros += 1

            agora += passo

        fechar_arquivo()
    finally:
        if arquivo is not None:
            arquivo.close()

    duracao = time.time() - t0
    print(f"\nConcluído em {duracao:.1f}s | Total: {total_registros:,} registros.")


if __name__ == "__main__":
    gerar_historico()