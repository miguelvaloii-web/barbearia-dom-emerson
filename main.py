#Barbearia.db
import json
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
import flet as ft

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

NOME_BARBEARIA = "BARBEARIA DOM EMERSON"
PIN_GESTOR = "1234"  # Altere para o PIN real do gestor
LINK_CLIENTES_PADRAO = "http://127.0.0.1:8550"
CODIGO_PAIS_PADRAO = "258"  # Moçambique


class Database:
    """
    - No PC (PyCharm): usa SQLite (barbearia_dom_emerson.db).
    - Na nuvem (Render): se existir DATABASE_URL, usa PostgreSQL.
    """

    def __init__(self, db_path: str = "barbearia_dom_emerson.db"):
        self.database_url = os.environ.get("DATABASE_URL", "").strip()
        self.is_postgres = bool(self.database_url)

        if self.is_postgres:
            if psycopg is None:
                raise RuntimeError("Instale psycopg[binary] para usar PostgreSQL.")
            self.conn = psycopg.connect(self.database_url, row_factory=dict_row)
            self.conn.autocommit = True
        else:
            self.conn = sqlite3.connect(db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row

        self.criar_tabela()

    def _executar(self, sql_sqlite: str, sql_pg: str, params: tuple = ()):
        if self.is_postgres:
            with self.conn.cursor() as cur:
                cur.execute(sql_pg, params)
                if cur.description is not None:
                    return cur.fetchall()
                return []
        else:
            cur = self.conn.cursor()
            cur.execute(sql_sqlite, params)
            rows = cur.fetchall() if cur.description is not None else []
            self.conn.commit()
            return rows

    def criar_tabela(self):
        sql_sqlite = """
            CREATE TABLE IF NOT EXISTS marcacoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente TEXT NOT NULL,
                telefone TEXT,
                categoria TEXT NOT NULL,
                servico TEXT NOT NULL,
                preco REAL NOT NULL,
                data TEXT NOT NULL,
                hora TEXT NOT NULL,
                status TEXT DEFAULT 'Pendente'
            )
        """
        sql_pg = """
            CREATE TABLE IF NOT EXISTS marcacoes (
                id SERIAL PRIMARY KEY,
                cliente TEXT NOT NULL,
                telefone TEXT,
                categoria TEXT NOT NULL,
                servico TEXT NOT NULL,
                preco DOUBLE PRECISION NOT NULL,
                data TEXT NOT NULL,
                hora TEXT NOT NULL,
                status TEXT DEFAULT 'Pendente'
            )
        """
        self._executar(sql_sqlite, sql_pg)

    def horarios_ocupados(self, data_str: str) -> list[str]:
        rows = self._executar(
            "SELECT hora FROM marcacoes WHERE data = ? AND status != 'Cancelado'",
            "SELECT hora FROM marcacoes WHERE data = %s AND status != 'Cancelado'",
            (data_str,),
        )
        return [row["hora"] for row in rows]

    def criar_marcacao(
        self,
        cliente: str,
        telefone: str,
        categoria: str,
        servico: str,
        preco: float,
        data_str: str,
        hora: str,
    ) -> tuple[bool, str]:
        if hora in self.horarios_ocupados(data_str):
            return False, f"O horário {hora} já está ocupado em {data_str}."

        self._executar(
            """
            INSERT INTO marcacoes (cliente, telefone, categoria, servico, preco, data, hora, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Pendente')
            """,
            """
            INSERT INTO marcacoes (cliente, telefone, categoria, servico, preco, data, hora, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'Pendente')
            """,
            (cliente, telefone, categoria, servico, preco, data_str, hora),
        )
        return True, f"Marcação registada na {NOME_BARBEARIA} para {data_str} às {hora}."

    def obter_marcacao(self, marcacao_id: int) -> dict | None:
        rows = self._executar(
            "SELECT * FROM marcacoes WHERE id = ?",
            "SELECT * FROM marcacoes WHERE id = %s",
            (marcacao_id,),
        )
        return dict(rows[0]) if rows else None

    def listar_marcacoes(self, filtro_data: str | None = None) -> list[dict]:
        if filtro_data:
            rows = self._executar(
                "SELECT * FROM marcacoes WHERE data = ? ORDER BY hora ASC",
                "SELECT * FROM marcacoes WHERE data = %s ORDER BY hora ASC",
                (filtro_data,),
            )
        else:
            rows = self._executar(
                "SELECT * FROM marcacoes ORDER BY id DESC",
                "SELECT * FROM marcacoes ORDER BY id DESC",
            )
        return [dict(row) for row in rows]

    def atualizar_status(self, marcacao_id: int, novo_status: str):
        self._executar(
            "UPDATE marcacoes SET status = ? WHERE id = ?",
            "UPDATE marcacoes SET status = %s WHERE id = %s",
            (novo_status, marcacao_id),
        )

    def resumo_dashboard(self) -> dict:
        marcacoes = self.listar_marcacoes()
        ativas = [m for m in marcacoes if m["status"] != "Cancelado"]
        concluidas = [m for m in marcacoes if m["status"] == "Concluído"]

        faturacao_prevista = sum(float(m["preco"]) for m in ativas)
        faturacao_realizada = sum(float(m["preco"]) for m in concluidas)
        ticket_medio = (faturacao_prevista / len(ativas)) if ativas else 0.0

        por_dia: dict[str, float] = {}
        for m in ativas:
            por_dia[m["data"]] = por_dia.get(m["data"], 0.0) + float(m["preco"])

        return {
            "total": len(marcacoes),
            "ativas": len(ativas),
            "concluidas": len(concluidas),
            "faturacao_prevista": faturacao_prevista,
            "faturacao_realizada": faturacao_realizada,
            "ticket_medio": ticket_medio,
            "por_dia": sorted(por_dia.items())[-5:],
        }


SERVICOS = [
    {"nome": "Corte Escovinha e barba", "preco_adulto": 60},
    {"nome": "Corte Pank mais barba", "preco_adulto": 80},
    {"nome": "Corte Careca com barba", "preco_adulto": 70},
    {"nome": "Corte Careca mais barba com navalha", "preco_adulto": 100},
    {"nome": "Corte Juba e barba com navalha", "preco_adulto": 70},
    {"nome": "Corte Barba com navalha", "preco_adulto": 50},
    {"nome": "Corte e pintar cabelo", "preco_adulto": 170},
    {"nome": "Pintar cabelo comprido", "preco_adulto": 250},
    {"nome": "Pintar a loiro", "preco_adulto": 300},
    {"nome": "Corte Pank", "preco_adulto": 70, "preco_adolescente": 70, "preco_crianca": 50},
    {"nome": "Corte escovinha com juba", "preco_adolescente": 50, "preco_crianca": 40},
    {"nome": "Cortar e pintar cabelo curto", "preco_adolescente": 150, "preco_crianca": 100},
    {"nome": "Cortar e pintar cabelo grande", "preco_adolescente": 180, "preco_crianca": 130},
    {"nome": "Pintar a loiro", "preco_adolescente": 200, "preco_crianca": 150},
]


def gerar_grade_horarios() -> list[str]:
    horarios = []
    actual = datetime.strptime("09:00", "%H:%M")
    fim = datetime.strptime("22:00", "%H:%M")
    while actual <= fim:
        horarios.append(actual.strftime("%H:%M"))
        actual += timedelta(minutes=45)
    return horarios


def normalizar_telefone_whatsapp(telefone: str) -> str:
    digitos = re.sub(r"\D", "", telefone or "")
    if not digitos:
        return ""
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if len(digitos) == 9 and digitos.startswith("8"):
        return f"{CODIGO_PAIS_PADRAO}{digitos}"
    return digitos


def enviar_whatsapp_automatico(telefone: str, dados: dict, evento: str = "marcacao") -> tuple[bool, str]:
    token = os.environ.get("WHATSAPP_TOKEN", "").strip()
    phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    template_name = os.environ.get("WHATSAPP_TEMPLATE_NAME", "").strip()
    lang_code = os.environ.get("WHATSAPP_TEMPLATE_LANG", "pt_PT").strip() or "pt_PT"

    numero = normalizar_telefone_whatsapp(telefone)
    if not numero:
        return False, "Contacto do cliente não informado ou inválido."
    if not token or not phone_id or not template_name:
        return False, "Envio automático pendente: configure WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID e WHATSAPP_TEMPLATE_NAME."

    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": numero,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": lang_code},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": str(dados["cliente"])},
                        {"type": "text", "text": str(dados["servico"])},
                        {"type": "text", "text": f"{float(dados['preco']):.0f} MT"},
                        {"type": "text", "text": str(dados["data"])},
                        {"type": "text", "text": str(dados["hora"])},
                        {"type": "text", "text": evento},
                    ],
                }
            ],
        },
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if 200 <= resp.status < 300:
                return True, "Notificação enviada ao WhatsApp do cliente."
            return False, f"Resposta inesperada do WhatsApp ({resp.status})."
    except urllib.error.HTTPError as e:
        detalhe = e.read().decode("utf-8", errors="ignore")
        return False, f"Erro WhatsApp API ({e.code}): {detalhe}"
    except Exception as e:
        return False, f"Falha ao enviar WhatsApp: {e}"


def disparar_whatsapp_em_segundo_plano(
    page: ft.Page,
    alvo_texto: ft.Text,
    telefone: str,
    dados: dict,
    evento: str,
):
    def _worker():
        ok, msg = enviar_whatsapp_automatico(telefone, dados, evento=evento)
        alvo_texto.value = msg
        alvo_texto.color = "#66BB6A" if ok else "#FFB74D"
        try:
            page.update()
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def main(page: ft.Page):
    page.title = NOME_BARBEARIA
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#121212"
    page.padding = 14
    page.scroll = ft.ScrollMode.AUTO

    db = Database()
    grade_horarios = gerar_grade_horarios()

    estado = {
        "aba": 0,  # 0 = Cliente, 1 = Área do Gestor
        "gestor_autenticado": False,
        "categoria": "Adulto",
        "servico": None,
        "preco": 0,
        "data": datetime.now().strftime("%d-%m-%Y"),
        "hora": None,
        "filtro_dashboard": "TODAS",
        "link_cliente": LINK_CLIENTES_PADRAO,
        "cadastro_concluido": False,
    }

    # --- Componentes Cliente ---
    txt_nome = ft.TextField(label="Seu nome", text_size=14)
    txt_telefone = ft.TextField(label="Contacto / WhatsApp (ex.: 84xxxxxx)", text_size=14)
    txt_data = ft.TextField(label="Data (DD-MM-AAAA)", value=estado["data"], text_size=14)

    txt_categoria_actual = ft.Text("Categoria: Adulto", size=13, color="#B0BEC5")
    botoes_categoria = ft.Row(spacing=8, wrap=True)
    coluna_servicos = ft.Column(spacing=6)
    grade_horas_ui = ft.Row(spacing=6, wrap=True)
    txt_resumo = ft.Container(
        padding=12,
        bgcolor="#1E1E1E",
        border_radius=10,
        content=ft.Text("Escolha categoria, corte e horário.", size=13),
    )
    txt_feedback = ft.Text("", size=13, weight=ft.FontWeight.BOLD)
    txt_status_envio_cliente = ft.Text("", size=12, color="#90CAF9")
    painel_pos_cadastro = ft.Column(spacing=8)

    # --- Componentes PIN / Gestor ---
    txt_pin = ft.TextField(
        label="PIN do Gestor",
        password=True,
        can_reveal_password=True,
        text_size=14,
    )
    txt_pin_erro = ft.Text("", size=12, color="#EF5350")
    txt_link_cliente = ft.TextField(
        label="Link HTTPS público para clientes",
        value=estado["link_cliente"],
        text_size=13,
    )
    txt_link_status = ft.Text("", size=12, color="#66BB6A")
    txt_status_envio_gestor = ft.Text("", size=12, color="#90CAF9")

    kpi_row = ft.Row(spacing=8, wrap=True)
    grafico_evolucao = ft.Column(spacing=6)
    lista_marcacoes_ui = ft.Column(spacing=8)
    corpo_app = ft.Column(spacing=12)

    def obter_preco(servico: dict, categoria: str) -> int:
        if categoria == "Adulto":
            return int(servico.get("preco_adulto", 0))
        if categoria == "Adolescente":
            return int(servico.get("preco_adolescente", servico.get("preco_adulto", 0)))
        return int(servico.get("preco_crianca", 0))

    def atualizar_resumo():
        servico_txt = estado["servico"] or "—"
        hora_txt = estado["hora"] or "—"
        preco_txt = f"{estado['preco']} MT" if estado["servico"] else "0 MT"
        txt_resumo.content = ft.Text(
            f"Cliente: {txt_nome.value or '—'} | {estado['categoria']}\n"
            f"Corte: {servico_txt} ({preco_txt})\n"
            f"Data: {estado['data']}  •  Hora: {hora_txt}",
            size=13,
        )

    def mudar_categoria(nova_categoria: str):
        estado["categoria"] = nova_categoria
        estado["servico"] = None
        estado["preco"] = 0
        txt_categoria_actual.value = f"Categoria: {nova_categoria}"
        renderizar_cliente()
        page.update()

    def selecionar_servico(nome: str, preco: int):
        estado["servico"] = nome
        estado["preco"] = preco
        atualizar_resumo()
        renderizar_servicos()
        page.update()

    def selecionar_hora(hora: str):
        estado["hora"] = hora
        atualizar_resumo()
        renderizar_horas()
        page.update()

    def aplicar_data(e):
        valor = (txt_data.value or "").strip()
        if valor:
            estado["data"] = valor
            estado["hora"] = None
            renderizar_horas()
            atualizar_resumo()
            page.update()

    def sair_ou_terminar(e):
        estado["cadastro_concluido"] = False
        estado["servico"] = None
        estado["preco"] = 0
        estado["hora"] = None
        txt_nome.value = ""
        txt_telefone.value = ""
        txt_status_envio_cliente.value = ""
        txt_feedback.value = "Sessão encerrada. Pronto para o próximo cliente."
        txt_feedback.color = "#90CAF9"
        renderizar_cliente()
        page.update()

    def renderizar_pos_cadastro():
        painel_pos_cadastro.controls.clear()
        if not estado["cadastro_concluido"]:
            return

        painel_pos_cadastro.controls = [
            ft.Container(
                padding=14,
                border_radius=12,
                bgcolor="#1B3320",
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Text(
                            "Marcação registada com sucesso!",
                            size=15,
                            weight=ft.FontWeight.BOLD,
                            color="#A5D6A7",
                        ),
                        txt_status_envio_cliente,
                        ft.Button(
                            content=ft.Text("Sair / Terminar"),
                            on_click=sair_ou_terminar,
                        ),
                    ],
                ),
            )
        ]

    def confirmar_marcacao(e):
        nome = (txt_nome.value or "").strip()
        telefone = (txt_telefone.value or "").strip()
        data_str = (txt_data.value or "").strip() or estado["data"]
        estado["data"] = data_str

        if not nome:
            txt_feedback.value = "Informe o nome do cliente."
            txt_feedback.color = "#EF5350"
            page.update()
            return
        if not estado["servico"]:
            txt_feedback.value = "Escolha um tipo de corte."
            txt_feedback.color = "#EF5350"
            page.update()
            return
        if not estado["hora"]:
            txt_feedback.value = "Escolha um horário disponível (09:00–22:00)."
            txt_feedback.color = "#EF5350"
            page.update()
            return

        dados_marcacao = {
            "cliente": nome,
            "telefone": telefone,
            "categoria": estado["categoria"],
            "servico": estado["servico"],
            "preco": float(estado["preco"]),
            "data": data_str,
            "hora": estado["hora"],
        }

        ok, msg = db.criar_marcacao(
            cliente=dados_marcacao["cliente"],
            telefone=dados_marcacao["telefone"],
            categoria=dados_marcacao["categoria"],
            servico=dados_marcacao["servico"],
            preco=dados_marcacao["preco"],
            data_str=dados_marcacao["data"],
            hora=dados_marcacao["hora"],
        )
        txt_feedback.value = msg
        txt_feedback.color = "#66BB6A" if ok else "#EF5350"

        if ok:
            estado["cadastro_concluido"] = True
            estado["hora"] = None
            txt_status_envio_cliente.value = "A enviar confirmação automática para o WhatsApp..."
            txt_status_envio_cliente.color = "#90CAF9"
            renderizar_cliente()
            disparar_whatsapp_em_segundo_plano(
                page=page,
                alvo_texto=txt_status_envio_cliente,
                telefone=telefone,
                dados=dados_marcacao,
                evento="Marcação registada",
            )
        page.update()

    def renderizar_botoes_categoria():
        botoes_categoria.controls.clear()
        for cat in ["Adulto", "Adolescente", "Crianca"]:
            ativo = estado["categoria"] == cat
            botoes_categoria.controls.append(
                ft.Button(
                    content=ft.Text(f"● {cat}" if ativo else cat),
                    on_click=lambda e, c=cat: mudar_categoria(c),
                )
            )

    def renderizar_servicos():
        coluna_servicos.controls.clear()
        for servico in SERVICOS:
            preco = obter_preco(servico, estado["categoria"])
            selecionado = estado["servico"] == servico["nome"]
            label = (
                f"{servico['nome']} — {preco} MT"
                if preco > 0
                else f"{servico['nome']} — Sob consulta"
            )
            coluna_servicos.controls.append(
                ft.Container(
                    padding=10,
                    border_radius=8,
                    bgcolor="#263238" if selecionado else "#1C1C1C",
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(label, size=13),
                            ft.Button(
                                content=ft.Text("Selecionado" if selecionado else "Escolher"),
                                on_click=lambda e, n=servico["nome"], p=preco: selecionar_servico(n, p),
                            ),
                        ],
                    ),
                )
            )

    def renderizar_horas():
        grade_horas_ui.controls.clear()
        ocupados = set(db.horarios_ocupados(estado["data"]))
        for hora in grade_horarios:
            ocupado = hora in ocupados
            escolhido = estado["hora"] == hora
            if ocupado:
                grade_horas_ui.controls.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        border_radius=8,
                        bgcolor="#3E2723",
                        content=ft.Text(f"{hora} (Ocupado)", size=12, color="#FFAB91"),
                    )
                )
            else:
                grade_horas_ui.controls.append(
                    ft.Button(
                        content=ft.Text(f"✓ {hora}" if escolhido else hora),
                        on_click=lambda e, h=hora: selecionar_hora(h),
                    )
                )

    def renderizar_cliente():
        renderizar_botoes_categoria()
        renderizar_servicos()
        renderizar_horas()
        atualizar_resumo()
        renderizar_pos_cadastro()

        link_atual = estado["link_cliente"]
        cartao_link_cliente = ft.Container(
            padding=12,
            border_radius=10,
            bgcolor="#1A2634",
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Text(
                        "Acesso online multiplataforma",
                        size=12,
                        weight=ft.FontWeight.BOLD,
                        color="#90CAF9",
                    ),
                    ft.Text(f"Link: {link_atual}", size=12, selectable=True),
                    ft.Button(
                        content=ft.Text("Sair / Limpar"),
                        on_click=sair_ou_terminar,
                    ),
                ],
            ),
        )

        corpo_app.controls = [
            ft.Text(NOME_BARBEARIA, size=22, weight=ft.FontWeight.BOLD),
            ft.Text("Agendamento online de clientes", size=13, color="#B0BEC5"),
            cartao_link_cliente,
            txt_nome,
            txt_telefone,
            ft.Row(
                controls=[
                    ft.Container(expand=True, content=txt_data),
                    ft.Button(content=ft.Text("Ver agenda"), on_click=aplicar_data),
                ]
            ),
            botoes_categoria,
            txt_categoria_actual,
            ft.Text("Tipos de corte", size=16, weight=ft.FontWeight.BOLD),
            coluna_servicos,
            ft.Text("Horários (09:00 às 22:00 • 45 min)", size=16, weight=ft.FontWeight.BOLD),
            grade_horas_ui,
            txt_resumo,
            ft.Button(content=ft.Text("Confirmar marcação"), on_click=confirmar_marcacao),
            txt_feedback,
            painel_pos_cadastro,
        ]

    def validar_pin(e):
        if (txt_pin.value or "").strip() == PIN_GESTOR:
            estado["gestor_autenticado"] = True
            txt_pin.value = ""
            txt_pin_erro.value = ""
            renderizar_dashboard()
        else:
            txt_pin_erro.value = "PIN incorreto. Tente novamente."
        page.update()

    def bloquear_gestor(e):
        estado["gestor_autenticado"] = False
        txt_pin.value = ""
        renderizar_bloqueio_gestor()
        page.update()

    def salvar_link_cliente(e):
        novo_link = (txt_link_cliente.value or "").strip()
        if novo_link:
            estado["link_cliente"] = novo_link
            txt_link_status.value = "Link HTTPS guardado para clientes."
        else:
            txt_link_status.value = "Informe um link válido."
        page.update()

    def renderizar_bloqueio_gestor():
        corpo_app.controls = [
            ft.Text(NOME_BARBEARIA, size=22, weight=ft.FontWeight.BOLD),
            ft.Container(
                padding=16,
                border_radius=12,
                bgcolor="#1E1E1E",
                content=ft.Column(
                    spacing=10,
                    controls=[
                        ft.Text("Área restrita do Gestor", size=18, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            "Clientes não têm acesso ao Dashboard. Digite o PIN para consultar marcações e evolução.",
                            size=13,
                            color="#B0BEC5",
                        ),
                        txt_pin,
                        ft.Button(content=ft.Text("Entrar no Dashboard"), on_click=validar_pin),
                        txt_pin_erro,
                    ],
                ),
            ),
        ]

    def alterar_status_dashboard(marcacao_id: int, novo_status: str):
        db.atualizar_status(marcacao_id, novo_status)
        dados = db.obter_marcacao(marcacao_id)
        if dados and novo_status in ("Confirmado", "Concluído"):
            txt_status_envio_gestor.value = f"A enviar notificação ({novo_status}) para {dados['cliente']}..."
            txt_status_envio_gestor.color = "#90CAF9"
            disparar_whatsapp_em_segundo_plano(
                page=page,
                alvo_texto=txt_status_envio_gestor,
                telefone=dados.get("telefone") or "",
                dados=dados,
                evento=f"Marcação {novo_status}",
            )
        renderizar_dashboard()
        page.update()

    def mudar_filtro_dashboard(filtro: str):
        estado["filtro_dashboard"] = filtro
        renderizar_dashboard()
        page.update()

    def renderizar_dashboard():
        if not estado["gestor_autenticado"]:
            renderizar_bloqueio_gestor()
            return

        resumo = db.resumo_dashboard()

        def card_kpi(titulo: str, valor: str):
            return ft.Container(
                width=165,
                padding=12,
                border_radius=10,
                bgcolor="#1E1E1E",
                content=ft.Column(
                    spacing=4,
                    controls=[
                        ft.Text(titulo, size=11, color="#90A4AE"),
                        ft.Text(valor, size=16, weight=ft.FontWeight.BOLD),
                    ],
                ),
            )

        kpi_row.controls = [
            card_kpi("Faturação prevista", f"{resumo['faturacao_prevista']:.0f} MT"),
            card_kpi("Concluído", f"{resumo['faturacao_realizada']:.0f} MT"),
            card_kpi("Ticket médio", f"{resumo['ticket_medio']:.0f} MT"),
            card_kpi("Marcações ativas", str(resumo["ativas"])),
        ]

        grafico_evolucao.controls.clear()
        max_val = max([v for _, v in resumo["por_dia"]], default=1.0) or 1.0
        for dia, total in resumo["por_dia"]:
            largura = max(24, int((total / max_val) * 220))
            grafico_evolucao.controls.append(
                ft.Row(
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(dia, size=12, width=90),
                        ft.Container(height=16, width=largura, border_radius=4, bgcolor="#4FC3F7"),
                        ft.Text(f"{total:.0f} MT", size=12),
                    ],
                )
            )
        if not grafico_evolucao.controls:
            grafico_evolucao.controls.append(ft.Text("Sem dados suficientes ainda.", size=12))

        marcacoes = db.listar_marcacoes()
        if estado["filtro_dashboard"] != "TODAS":
            marcacoes = [m for m in marcacoes if m["status"] == estado["filtro_dashboard"]]

        lista_marcacoes_ui.controls.clear()
        for m in marcacoes:
            mid = m["id"]
            lista_marcacoes_ui.controls.append(
                ft.Container(
                    padding=12,
                    border_radius=10,
                    bgcolor="#1C1C1C",
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text(
                                f"{m['data']} às {m['hora']} • {m['cliente']} ({m['categoria']})",
                                weight=ft.FontWeight.BOLD,
                                size=14,
                            ),
                            ft.Text(
                                f"{m['servico']} — {m['preco']:.0f} MT | Estado: {m['status']}",
                                size=12,
                                color="#CFD8DC",
                            ),
                            ft.Row(
                                spacing=6,
                                wrap=True,
                                controls=[
                                    ft.Button(
                                        content=ft.Text("Confirmar"),
                                        on_click=lambda e, i=mid: alterar_status_dashboard(i, "Confirmado"),
                                    ),
                                    ft.Button(
                                        content=ft.Text("Concluir"),
                                        on_click=lambda e, i=mid: alterar_status_dashboard(i, "Concluído"),
                                    ),
                                    ft.Button(
                                        content=ft.Text("Cancelar"),
                                        on_click=lambda e, i=mid: alterar_status_dashboard(i, "Cancelado"),
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )

        filtros = ft.Row(
            spacing=6,
            wrap=True,
            controls=[
                ft.Button(content=ft.Text("Todas"), on_click=lambda e: mudar_filtro_dashboard("TODAS")),
                ft.Button(content=ft.Text("Pendente"), on_click=lambda e: mudar_filtro_dashboard("Pendente")),
                ft.Button(content=ft.Text("Confirmado"), on_click=lambda e: mudar_filtro_dashboard("Confirmado")),
                ft.Button(content=ft.Text("Concluído"), on_click=lambda e: mudar_filtro_dashboard("Concluído")),
            ],
        )

        modo_db = "PostgreSQL (Nuvem)" if db.is_postgres else "SQLite (Local no PC)"
        painel_link = ft.Container(
            padding=12,
            border_radius=10,
            bgcolor="#1E1E1E",
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Text(f"Base de dados ativa: {modo_db}", size=12, color="#90CAF9"),
                    ft.Text("Link HTTPS para clientes", size=13, weight=ft.FontWeight.BOLD),
                    txt_link_cliente,
                    ft.Button(content=ft.Text("Guardar link"), on_click=salvar_link_cliente),
                    txt_link_status,
                ],
            ),
        )

        corpo_app.controls = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(f"{NOME_BARBEARIA} • Gestor", size=20, weight=ft.FontWeight.BOLD),
                    ft.Button(content=ft.Text("Bloquear"), on_click=bloquear_gestor),
                ],
            ),
            painel_link,
            txt_status_envio_gestor,
            kpi_row,
            ft.Text("Evolução por dia (faturação prevista)", size=15, weight=ft.FontWeight.BOLD),
            grafico_evolucao,
            ft.Text("Marcações", size=15, weight=ft.FontWeight.BOLD),
            filtros,
            lista_marcacoes_ui,
        ]

    def ao_trocar_aba(e):
        estado["aba"] = e.control.selected_index
        if estado["aba"] == 0:
            renderizar_cliente()
        else:
            renderizar_dashboard()
        page.update()

    page.navigation_bar = ft.NavigationBar(
        selected_index=0,
        on_change=ao_trocar_aba,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.CONTENT_CUT, label="Agendar"),
            ft.NavigationBarDestination(icon=ft.Icons.LOCK, label="Gestor"),
        ],
    )

    renderizar_cliente()
    page.add(corpo_app)


if __name__ == "__main__":
    porta = int(os.environ.get("PORT", 8550))
    em_nuvem = "PORT" in os.environ
    host = "0.0.0.0" if em_nuvem else "127.0.0.1"
    ft.run(main, host=host, port=porta, view=ft.AppView.WEB_BROWSER)