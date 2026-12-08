import json
import random
import time

import paho.mqtt.client as mqtt
from datetime import datetime, timezone, timedelta
from paho.mqtt.enums import CallbackAPIVersion

FUSO_BR = timezone(timedelta(hours=-3))
def timestamp_atual(agora):
    return agora.isoformat(timespec="seconds")

# =====================================================================
# CONFIGURAÇÃO DO BROKER (mantida do código original)
# =====================================================================
BROKER_IP = "54.146.232.205"
PORTA = 1883
TOPICO_BASE = "academia"

# =====================================================================
# CONFIGURAÇÃO DA SIMULAÇÃO (ajuste aqui o volume e as probabilidades)
# =====================================================================
INTERVALO_CICLO = 30              # 30 segundos entre cada ciclo de publicação

# =====================================================================
# PARÂMETROS DE SIMULAÇÃO (ATENÇÃO: não mexer)
# =====================================================================
HORA_ABERTURA = 6                 # 8h de abertura
HORA_FECHAMENTO = 23              # 20h de fechamento

DIAS_SEMANA_POR_ALUNO = (4, 6)    # cada aluno treina de 2 a 5 dias fixos na semana
EXERCICIOS_POR_TREINO = (3, 5)    # 1 treino diário tem de 3 a 5 exercícios
DURACAO_EXERCICIO = (7, 10)      # 10 a 20 ciclos x 30s = 5 a 10 min por exercício
DESCANSO_CICLOS = (1, 3)          # 1 a 3 ciclos (30s a 1m30s) entre um exercício e outro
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

ALUNOS_MAX_POR_UNIDADE = 50      # 45 alunos cadastrados na unidade mais popular
# DURACAO_TREINO = (10, 30)      # 10 a 30 ciclos (com 3 s => 5 a 15 min)
PROB_INICIAR_TREINO = 0.10       # 35% de chance por ciclo de um aluno começar a treinar
DURACAO_USO_EQUIP = (4, 7)       # 2 a 4 ciclos (1 a 2 minutos) que um equipamento fica em uso
PROB_INICIO_USO = 0.85           # multiplicada pela popularidade do equipamento

# Anomalias (tudo em probabilidade por ciclo)
PROB_ANOMALIA_ALUNO = 0.12       # 5% de chance de um aluno ter uma anomalia (pico de temperatura, BPM ou SpO2 baixo)
DURACAO_ANOMALIA = (3, 5)        # 1 a 2 ciclos que o pico dura
PROB_SENSOR_OFFLINE = 0.01       # 1% de chance de queda do sensor de presença
PROB_ANEL_OFFLINE = 0.01         # 1% de chance de queda do anel
DURACAO_OFFLINE = (2, 5)         # 2 a 5 ciclos offline (anel usa a metade)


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

def academia_aberta(agora):
    return HORA_ABERTURA <= agora.hour < HORA_FECHAMENTO

def atualizar_equipamento(eq, agora):
    """Avança o estado de um equipamento em 1 ciclo e devolve o payload."""
    aberta = academia_aberta(agora)
    fator_hora = FATOR_HORA.get(agora.hour, 0.3)

    # 1) Estado de uso (se fechou a academia, libera o equipamento)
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

    # 2) Distância caminha gradualmente até o alvo
    alvo = eq["distancia_uso"] if eq["em_uso"] else eq["distancia_livre"]
    eq["distancia_atual"] += (alvo - eq["distancia_atual"]) * 0.6 + random.uniform(-1.5, 1.5)
    eq["distancia_atual"] = max(2.0, min(400.0, eq["distancia_atual"]))

    # 3) Queda do sensor
    if eq["offline_restante"] > 0:
        eq["offline_restante"] -= 1
    elif random.random() < PROB_SENSOR_OFFLINE:
        eq["offline_restante"] = random.randint(*DURACAO_OFFLINE)
        print(f"  [FALHA] Sensor offline: {eq['equipamento_id']}")

    # 4) Monta o payload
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
                "dias_treino": set(random.sample(range(7), random.randint(*DIAS_SEMANA_POR_ALUNO))),  # 0=Seg ... 6=Dom
                "ultimo_dia_treino": None,        # guarda a data (YYYY-MM-DD) do último treino
                "exercicios_restantes": 0,        # quantos exercícios faltam no treino de hoje
                "descanso_restante": 0,           # ciclos de pausa até começar o próximo exercício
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
    """Sorteia o próximo exercício (diferente do anterior) e zera os ciclos dele."""
    opcoes = [atv for atv in ATIVIDADES if atv != a["atividade"]]
    a["atividade"] = random.choice(opcoes)
    a["duracao_total"] = random.randint(*DURACAO_EXERCICIO)
    a["ciclos_restantes"] = a["duracao_total"]
    a["intensidade_base"] = ATIVIDADES[a["atividade"]] + random.uniform(-0.1, 0.1)
    a["intensidade"] = 0.4


def iniciar_treino_diario(a, hoje):
    """Inicia a sessão única do dia do aluno."""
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
    print(f"  [TREINO] {a['aluno_id']} começou {a['atividade']} em {a['unidade']} "
          f"({a['exercicios_restantes']} exercícios)")


def atualizar_aluno(a, agora):
    """Avança o estado do aluno em 1 ciclo. Devolve o payload ou None se está fora."""
    aberta = academia_aberta(agora)
    hoje = agora.date()

    # Se fechou a academia às 20h, encerra qualquer treino em andamento
    if not aberta:
        if a["treinando"]:
            a["treinando"] = False
            a["anomalia_restante"] = 0
            print(f"  [TREINO] {a['aluno_id']} encerrou (academia fechou)")
        return None

    # Aluno fora da academia: só entra se for dia de treino dele e ainda não treinou hoje
    if not a["treinando"]:
        fator_hora = FATOR_HORA.get(agora.hour, 0.3)
        pode_treinar = (agora.weekday() in a["dias_treino"]) and (a["ultimo_dia_treino"] != hoje)
        if pode_treinar and random.random() < PROB_INICIAR_TREINO * fator_hora:
            iniciar_treino_diario(a, hoje)
        else:
            return None

    # 1) Fase do treino: descanso entre exercícios OU executando exercício
    em_descanso = a["descanso_restante"] > 0
    if em_descanso:
        fator = 0.25  # sinais vitais desaceleram levemente na pausa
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

    # 2) Sinais vitais caminham em direção ao alvo
    bpm_alvo = a["fc_repouso"] + (a["fc_max"] - a["fc_repouso"]) * fator
    a["bpm"] += (bpm_alvo - a["bpm"]) * 0.15 + random.uniform(-2, 2)
    a["bpm"] = max(50.0, min(175.0, a["bpm"]))

    temp_alvo = 36.6 + 1.0 * fator
    a["temp"] += (temp_alvo - a["temp"]) * 0.03 + random.uniform(-0.03, 0.03)
    a["temp"] = max(36.0, min(37.8, a["temp"]))

    spo2_alvo = 98 - 2 * fator
    a["spo2"] += (spo2_alvo - a["spo2"]) * 0.2 + random.uniform(-0.3, 0.3)
    a["spo2"] = max(94.0, min(100.0, a["spo2"]))

    # 3) Anomalia temporária
    bpm_pub, temp_pub, spo2_pub = a["bpm"], a["temp"], a["spo2"]
    if a["anomalia_restante"] == 0 and random.random() < PROB_ANOMALIA_ALUNO:
        a["anomalia_tipo"] = random.choices(
            ["bpm", "temperatura", "spo2"],
            weights=[0.55, 0.30, 0.15],
            k=1
        )[0]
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

    # 5) Monta o payload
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

    # 6) Avança descanso ou troca de exercício / fim do treino do dia
    if em_descanso:
        a["descanso_restante"] -= 1
        if a["descanso_restante"] == 0:
            iniciar_proximo_exercicio(a)
            print(f"  [TROCA] {a['aluno_id']} foi para {a['atividade']}")
    else:
        a["ciclos_restantes"] -= 1
        if a["ciclos_restantes"] <= 0:
            a["exercicios_restantes"] -= 1
            if a["exercicios_restantes"] > 0:
                a["descanso_restante"] = random.randint(*DESCANSO_CICLOS)
            else:
                a["treinando"] = False
                a["anomalia_restante"] = 0
                print(f"  [TREINO] {a['aluno_id']} terminou o treino do dia em {a['unidade']}")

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
            agora = datetime.now(FUSO_BR)
            print(f"\n--- Ciclo {ciclo} ({agora.strftime('%H:%M:%S')}) ---")

            # Equipamentos
            msgs_equip = em_uso = offline = 0
            for eq in equipamentos:
                payload = atualizar_equipamento(eq, agora)
                topico = f"{TOPICO_BASE}/{eq['unidade']}/equipamentos/{eq['equipamento_id']}/presenca"
                publicar(client, topico, payload)
                msgs_equip += 1
                em_uso += eq["em_uso"]
                offline += payload["sensor_status"] == "offline"

            # Alunos
            msgs_alunos = 0
            for a in alunos:
                payload = atualizar_aluno(a, agora)
                if payload is not None:
                    topico = f"{TOPICO_BASE}/{a['unidade']}/alunos/{a['aluno_id']}/anel"
                    publicar(client, topico, payload)
                    msgs_alunos += 1

            print(f"[Ciclo {ciclo}] Equipamentos: {msgs_equip} msgs ({em_uso} em uso, {offline} offline) | "
                  f"Alunos: {msgs_alunos} msgs (treinando agora)")

            # Espera só o que falta para completar os 30 segundos
            time.sleep(max(0, INTERVALO_CICLO - (time.time() - inicio)))

    except KeyboardInterrupt:
        print("\nEncerrando o publicador...")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()