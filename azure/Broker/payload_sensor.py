import json
import random
import time

import paho.mqtt.client as mqtt
from datetime import datetime, timezone, timedelta
from paho.mqtt.enums import CallbackAPIVersion

FUSO_BR = timezone(timedelta(hours=-3))
def timestamp_atual():
    return datetime.now(FUSO_BR).isoformat(timespec="seconds")

# =====================================================================
# CONFIGURAÇÃO DO BROKER (mantida do código original)
# =====================================================================
BROKER_IP = "3.85.18.175"
PORTA = 1883
TOPICO_BASE = "academia"

# =====================================================================
# CONFIGURAÇÃO DA SIMULAÇÃO (ajuste aqui o volume e as probabilidades)
# =====================================================================
INTERVALO_CICLO = 3          # segundos entre cada ciclo de publicação

# Popularidade de cada unidade (0 a 1): define lotação e uso de equipamentos
UNIDADES = {
    "pinheiros": 0.90,
    "moema": 0.80,
    "centro": 0.70,
    "paulista": 0.60,
    "campinas": 0.20,
    "santo_andre": 0.15,
    "guarulhos": 0.10,
}

# Equipamentos de cada unidade: quantidade e popularidade do tipo (0 a 1)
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

# Atividades do aluno e intensidade média (0 a 1, quanto do esforço máximo)
ATIVIDADES = {
    "musculacao": 0.60,
    "bicicleta": 0.70,
    "eliptico": 0.72,
    "esteira": 0.80,
}

ALUNOS_MAX_POR_UNIDADE = 40      # alunos cadastrados na unidade mais popular
DURACAO_TREINO = (100, 300)      # em ciclos (com 3 s => 5 a 15 min)
PROB_INICIAR_TREINO = 0.05       # chance por ciclo de um aluno começar a treinar
DURACAO_USO_EQUIP = (4, 12)      # ciclos que um equipamento fica em uso
PROB_INICIO_USO = 0.30           # multiplicada pela popularidade do equipamento

# Anomalias (tudo em probabilidade por ciclo)
PROB_ANOMALIA_ALUNO = 0.02       # pico de temperatura, BPM ou SpO2 baixo
DURACAO_ANOMALIA = (2, 4)        # ciclos que o pico dura
PROB_SENSOR_OFFLINE = 0.002      # queda do sensor de presença
PROB_ANEL_OFFLINE = 0.002        # queda do anel
DURACAO_OFFLINE = (10, 40)       # ciclos offline (anel usa a metade)


# =====================================================================
# EQUIPAMENTOS (sensor de presença HC-SR04)
# =====================================================================
def criar_equipamentos():
    """Cria a lista de equipamentos de todas as unidades, cada um com seu estado."""
    lista = []
    for unidade, pop_unidade in UNIDADES.items():
        for tipo, cfg in EQUIPAMENTOS.items():
            for numero in range(1, cfg["qtd"] + 1):
                distancia_livre = random.uniform(150, 250)  # distância até a parede/fundo
                lista.append({
                    "unidade": unidade,
                    "tipo": tipo,
                    "equipamento_id": f"{unidade}-{tipo}-{numero:02d}",
                    "popularidade": pop_unidade * cfg["popularidade"],
                    "em_uso": False,
                    "ciclos_restantes": 0,
                    "distancia_livre": distancia_livre,
                    "distancia_uso": random.uniform(30, 70),  # distância até o aluno
                    "distancia_atual": distancia_livre,
                    "offline_restante": 0,
                })
    return lista


def atualizar_equipamento(eq):
    """Avança o estado de um equipamento em 1 ciclo e devolve o payload."""
    # 1) Estado de uso (físico, continua mesmo com o sensor offline)
    if eq["em_uso"]:
        eq["ciclos_restantes"] -= 1
        if eq["ciclos_restantes"] <= 0:
            eq["em_uso"] = False
    elif random.random() < PROB_INICIO_USO * eq["popularidade"]:
        eq["em_uso"] = True
        eq["ciclos_restantes"] = random.randint(*DURACAO_USO_EQUIP)

    # 2) Distância caminha gradualmente até o alvo (aluno chegando/saindo)
    alvo = eq["distancia_uso"] if eq["em_uso"] else eq["distancia_livre"]
    eq["distancia_atual"] += (alvo - eq["distancia_atual"]) * 0.6 + random.uniform(-1.5, 1.5)
    eq["distancia_atual"] = max(2.0, min(400.0, eq["distancia_atual"]))  # faixa do HC-SR04

    # 3) Queda do sensor
    if eq["offline_restante"] > 0:
        eq["offline_restante"] -= 1
    elif random.random() < PROB_SENSOR_OFFLINE:
        eq["offline_restante"] = random.randint(*DURACAO_OFFLINE)
        print(f"  [FALHA] Sensor offline: {eq['equipamento_id']}")

    # 4) Monta o payload (sem distância quando offline)
    online = eq["offline_restante"] == 0
    payload = {
        "unidade": eq["unidade"],
        "equipamento_id": eq["equipamento_id"],
        "tipo": eq["tipo"],
        "sensor": "HC-SR04",
        "sensor_status": "online" if online else "offline",
        "timestamp": timestamp_atual(),
    }
    if online:
        payload["distancia_cm"] = round(eq["distancia_atual"], 1)
    return payload


# =====================================================================
# ALUNOS (Smart Ring com PPG e NTC)
# =====================================================================
def criar_alunos():
    """Cria os alunos de todas as unidades. Começam fora de treino."""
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
                # Dados internos (NÃO são publicados, só servem para a simulação)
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


def iniciar_treino(a):
    """Prepara o estado do aluno para começar um treino novo."""
    a["treinando"] = True
    a["duracao_total"] = random.randint(*DURACAO_TREINO)
    a["ciclos_restantes"] = a["duracao_total"]
    a["contador_treinos"] += 1
    a["treino_id"] = a["numero"] * 1000 + a["contador_treinos"]  # único por aluno/treino
    a["atividade"] = random.choice(list(ATIVIDADES))
    a["intensidade_base"] = ATIVIDADES[a["atividade"]] + random.uniform(-0.1, 0.1)
    a["intensidade"] = 0.4
    a["bpm"] = a["fc_repouso"] + random.uniform(0, 10)
    a["spo2"] = random.uniform(97, 99)
    a["temp"] = random.uniform(36.2, 36.8)
    print(f"  [TREINO] {a['aluno_id']} começou {a['atividade']} em {a['unidade']}")


def atualizar_aluno(a):
    """Avança o estado do aluno em 1 ciclo. Devolve o payload ou None se está fora."""
    # Aluno fora da academia: não envia nada (não aparece em "alunos na rede agora")
    if not a["treinando"]:
        if random.random() < PROB_INICIAR_TREINO:
            iniciar_treino(a)
        else:
            return None

    # 1) Fase do treino: aquece, mantém, desacelera
    progresso = 1 - a["ciclos_restantes"] / a["duracao_total"]
    if progresso < 0.10:
        fator = 0.5
    elif progresso > 0.90:
        fator = 0.4
    else:
        # Intensidade varia aos poucos em torno da base da atividade
        a["intensidade"] += random.uniform(-0.03, 0.03)
        a["intensidade"] = max(a["intensidade_base"] - 0.15,
                               min(a["intensidade_base"] + 0.15, a["intensidade"]))
        fator = a["intensidade"]

    # 2) Sinais vitais caminham em direção ao alvo (sem saltos)
    bpm_alvo = a["fc_repouso"] + (a["fc_max"] - a["fc_repouso"]) * fator
    a["bpm"] += (bpm_alvo - a["bpm"]) * 0.15 + random.uniform(-2, 2)
    a["bpm"] = max(50.0, min(175.0, a["bpm"]))  # faixa normal; picos vêm da anomalia

    temp_alvo = 36.6 + 1.0 * fator
    a["temp"] += (temp_alvo - a["temp"]) * 0.03 + random.uniform(-0.03, 0.03)
    a["temp"] = max(36.0, min(37.8, a["temp"]))

    spo2_alvo = 98 - 2 * fator
    a["spo2"] += (spo2_alvo - a["spo2"]) * 0.2 + random.uniform(-0.3, 0.3)
    a["spo2"] = max(94.0, min(100.0, a["spo2"]))

    # 3) Anomalia (pico temporário, o estado real do aluno não muda)
    bpm_pub, temp_pub, spo2_pub = a["bpm"], a["temp"], a["spo2"]
    if a["anomalia_restante"] == 0 and random.random() < PROB_ANOMALIA_ALUNO:
        a["anomalia_tipo"] = random.choice(["temperatura", "bpm", "spo2"])
        a["anomalia_restante"] = random.randint(*DURACAO_ANOMALIA)
        print(f"  [ANOMALIA] {a['aluno_id']} ({a['unidade']}): {a['anomalia_tipo']}")
    if a["anomalia_restante"] > 0:
        if a["anomalia_tipo"] == "temperatura":
            temp_pub = random.uniform(38.0, 39.2)
        elif a["anomalia_tipo"] == "bpm":
            bpm_pub = random.uniform(181, 200)
        else:
            spo2_pub = random.uniform(86, 91)
        a["anomalia_restante"] -= 1

    # 4) Queda do anel
    if a["offline_restante"] > 0:
        a["offline_restante"] -= 1
    elif random.random() < PROB_ANEL_OFFLINE:
        a["offline_restante"] = random.randint(DURACAO_OFFLINE[0] // 2, DURACAO_OFFLINE[1] // 2)
        print(f"  [FALHA] Anel offline: {a['aluno_id']}")

    # 5) Monta o payload (sem leituras quando offline)
    online = a["offline_restante"] == 0
    payload = {
        "unidade": a["unidade"],
        "aluno_id": a["aluno_id"],
        "anel_id": a["anel_id"],
        "sensor_status": "online" if online else "offline",
        "treino_id": a["treino_id"],
        "atividade": a["atividade"],
        "timestamp": timestamp_atual(),
    }
    if online:
        payload["bpm"] = int(round(bpm_pub))
        payload["spo2"] = int(round(spo2_pub))
        payload["temperatura_c"] = round(temp_pub, 2)

    # 6) Fim do treino
    a["ciclos_restantes"] -= 1
    if a["ciclos_restantes"] <= 0:
        a["treinando"] = False
        a["anomalia_restante"] = 0
        print(f"  [TREINO] {a['aluno_id']} terminou o treino em {a['unidade']}")

    return payload


# =====================================================================
# MQTT
# =====================================================================
def on_connect(client, userdata, flags, reason_code, properties):
    """Callback de conexão (assinatura da CallbackAPIVersion.VERSION2)."""
    if reason_code == 0:
        print(f"Conectado ao broker {BROKER_IP}:{PORTA}")
    else:
        print(f"Falha na conexão: {reason_code}")


def publicar(client, topico, payload):
    client.publish(topico, json.dumps(payload))


def main():
    equipamentos = criar_equipamentos()
    alunos = criar_alunos()
    print(f"Simulando {len(UNIDADES)} unidades, {len(equipamentos)} sensores de presença "
          f"e {len(alunos)} alunos com anel.")

    client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id="simulador-biofit")
    client.username_pw_set("cliente_a", "urubu100")
    client.on_connect = on_connect
    client.connect(BROKER_IP, PORTA, 60)
    client.loop_start()  # thread de rede: mantém o keepalive e a reconexão

    try:
        ciclo = 0
        while True:
            ciclo += 1
            inicio = time.time()
            print(f"\n--- Ciclo {ciclo} ---")

            # Equipamentos
            msgs_equip = em_uso = offline = 0
            for eq in equipamentos:
                payload = atualizar_equipamento(eq)
                topico = f"{TOPICO_BASE}/{eq['unidade']}/equipamentos/{eq['equipamento_id']}/presenca"
                publicar(client, topico, payload)
                msgs_equip += 1
                em_uso += eq["em_uso"]
                offline += payload["sensor_status"] == "offline"

            # Alunos
            msgs_alunos = 0
            for a in alunos:
                payload = atualizar_aluno(a)
                if payload is not None:
                    topico = f"{TOPICO_BASE}/{a['unidade']}/alunos/{a['aluno_id']}/anel"
                    publicar(client, topico, payload)
                    msgs_alunos += 1

            print(f"[Ciclo {ciclo}] Equipamentos: {msgs_equip} msgs ({em_uso} em uso, {offline} offline) | "
                  f"Alunos: {msgs_alunos} msgs (treinando agora)")

            # Espera só o que falta para completar o intervalo
            time.sleep(max(0, INTERVALO_CICLO - (time.time() - inicio)))

    except KeyboardInterrupt:
        print("\nEncerrando o publicador...")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()