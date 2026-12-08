import json
import random
import time
from datetime import datetime, timezone, timedelta

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

FUSO_BR = timezone(timedelta(hours=-3))


def timestamp_atual(agora):
    return agora.isoformat(timespec="seconds")


# =====================================================================
# CONFIGURAÇÃO DO BROKER
# =====================================================================
BROKER_IP = "3.90.250.122"
PORTA = 1883
TOPICO_BASE = "academia"

# =====================================================================
# PARÂMETROS DE SIMULAÇÃO (mesmos do payload_sensor.py)
# =====================================================================
INTERVALO_CICLO = 30
HORA_ABERTURA = 6
HORA_FECHAMENTO = 23

DIAS_SEMANA_POR_ALUNO = (4, 6)
EXERCICIOS_POR_TREINO = (3, 5)
DURACAO_EXERCICIO = (7, 10)
DESCANSO_CICLOS = (1, 3)

FATOR_HORA = {
    6: 0.4,
    7: 1.5,
    8: 1.9,
    9: 1.3,
    10: 0.8,
    11: 0.9,
    12: 1.5,
    13: 1.4,
    14: 2.5,
    15: 1.5,
    16: 0.8,
    17: 1.4,
    18: 1.9,
    19: 2.2,
    20: 1.8,
    21: 1.0,
    22: 0.4
}

# Popularidade de cada unidade (0 a 1): define lotação e uso de equipamentos
UNIDADES = {
    "pinheiros": 0.90,
    # "moema": 0.80,
    "centro": 0.70,
    "paulista": 0.60,
    # "campinas": 0.20,
    "santo_andre": 0.15,
    "guarulhos": 0.10,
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

ALUNOS_MAX_POR_UNIDADE = 50
PROB_INICIAR_TREINO = 0.10
DURACAO_USO_EQUIP = (4, 7)
PROB_INICIO_USO = 0.85

PROB_ANOMALIA_ALUNO = 0.12
DURACAO_ANOMALIA = (3, 5)
PROB_SENSOR_OFFLINE = 0.01
PROB_ANEL_OFFLINE = 0.01
DURACAO_OFFLINE = (2, 5)


# =====================================================================
# EQUIPAMENTOS E ALUNOS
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


def atualizar_equipamento(eq, agora):
    aberta = academia_aberta(agora)
    fator_hora = FATOR_HORA.get(agora.hour, 0.3)

    if not aberta:
        eq["em_uso"] = False
        eq["ciclos_restantes"] = 0
    elif eq["em_uso"]:
        eq["ciclos_restantes"] -= 1
        if eq["ciclos_restantes"] <= 0:
            eq["em_uso"] = False
    elif random.random() < PROB_INICIO_USO * eq["popularidade"] * fator_hora:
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
        "timestamp": timestamp_atual(agora),
    }
    if online:
        payload["distancia_cm"] = round(eq["distancia_atual"], 1)
    return payload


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


def atualizar_aluno(a, agora):
    aberta = academia_aberta(agora)
    hoje = agora.date()

    if not aberta:
        if a["treinando"]:
            a["treinando"] = False
            a["anomalia_restante"] = 0
        return None

    if not a["treinando"]:
        fator_hora = FATOR_HORA.get(agora.hour, 0.3)
        pode_treinar = (agora.weekday() in a["dias_treino"]) and (a["ultimo_dia_treino"] != hoje)
        if pode_treinar and random.random() < PROB_INICIAR_TREINO * fator_hora:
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
        a["anomalia_tipo"] = random.choices(
            ["bpm", "temperatura", "spo2"],
            weights=[0.55, 0.30, 0.15],
            k=1,
        )[0]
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
        "timestamp": timestamp_atual(agora),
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
# EXECUÇÃO RETROATIVA (06:00 ATÉ AGORA)
# =====================================================================
def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print(f"Conectado ao broker {BROKER_IP}:{PORTA}")
    else:
        print(f"Falha na conexão: {reason_code}")


def main():
    agora_real = datetime.now(FUSO_BR)
    cursor = agora_real.replace(hour=HORA_ABERTURA, minute=0, second=0, microsecond=0)

    if agora_real < cursor:
        print("A academia ainda não abriu hoje (abertura às 06:00).")
        return

    equipamentos = criar_equipamentos()
    alunos = criar_alunos()

    client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id="backfill-hoje-biofit")
    client.username_pw_set("cliente_a", "urubu100")
    client.on_connect = on_connect
    client.connect(BROKER_IP, PORTA, 60)
    client.loop_start()
    time.sleep(1)

    total_ciclos = int((agora_real - cursor).total_seconds() // INTERVALO_CICLO) + 1
    print(f"Populando de {cursor.strftime('%H:%M:%S')} até {agora_real.strftime('%H:%M:%S')} ({total_ciclos} ciclos)...")

    ciclo = 0
    total_msgs = 0

    try:
        while cursor <= agora_real:
            ciclo += 1

            for eq in equipamentos:
                payload = atualizar_equipamento(eq, cursor)
                topico = f"{TOPICO_BASE}/{eq['unidade']}/equipamentos/{eq['equipamento_id']}/presenca"
                client.publish(topico, json.dumps(payload))
                total_msgs += 1

            for a in alunos:
                payload = atualizar_aluno(a, cursor)
                if payload is not None:
                    topico = f"{TOPICO_BASE}/{a['unidade']}/alunos/{a['aluno_id']}/anel"
                    client.publish(topico, json.dumps(payload))
                    total_msgs += 1

            if cursor.minute % 30 == 0 and cursor.second < INTERVALO_CICLO:
                print(f"  [{cursor.strftime('%H:%M')}] {ciclo}/{total_ciclos} ciclos enviados...")

            cursor += timedelta(seconds=INTERVALO_CICLO)
            # Pausa mínima para o Telegraf e o broker absorverem sem perda de pacotes
            time.sleep(0.015)

        print(f"Concluído! {total_msgs} mensagens publicadas. Aguardando fila finalizar...")
        time.sleep(2)
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()