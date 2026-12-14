import asyncio
import contextlib
import io
import os
import shutil
import socket
import sys
import tempfile
import traceback
import types
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
warnings.simplefilter("ignore")
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


class LocalOnlySocket(socket.socket):
    def connect(self, address, *args, **kwargs):
        self.check(address)
        return super().connect(address, *args, **kwargs)

    def connect_ex(self, address, *args, **kwargs):
        self.check(address)
        return super().connect_ex(address, *args, **kwargs)

    @staticmethod
    def check(address):
        # Циклу событий asyncio нужна пара сокетов на 127.0.0.1
        if not (isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1", "localhost")):
            raise RuntimeError("Тесту нужен доступ в сеть, а его не должно быть")


socket.socket = LocalOnlySocket


async def no_sleep(seconds):
    return None


asyncio.sleep = no_sleep

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS  " if cond else "FAIL  ") + name + ("" if cond or not detail else "  [%s]" % detail))


def make_pdf(path):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    lines = [
        "A Trojan program disguises itself as legitimate software and does not copy itself to other files.",
        "The user launches it voluntarily and the program performs its hidden task in the background.",
        "A computer virus inserts its code into executable files and spreads together with them.",
        "A network worm copies itself over the network without any action from the user.",
        "A keylogger records every keystroke and sends the log to the operator.",
        "Rootkits hide the presence of malicious code in the system from the user and from antivirus tools.",
        "Ransomware encrypts the files of the victim and demands a payment for the decryption key.",
        "A backdoor opens a hidden channel that lets the attacker control the infected machine.",
        "Dynamic analysis runs the sample in a controlled environment and watches its behaviour.",
        "A debugger pauses the program at a chosen point and shows the state of its memory.",
    ]
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)}),
    })
    text = ["BT", "/F1 12 Tf"]
    y = 750
    for line in lines:
        text.append("1 0 0 1 72 %d Tm (%s) Tj" % (y, line))
        y -= 18
    text.append("ET")
    content = DecodedStreamObject()
    content.set_data("\n".join(text).encode())
    page[NameObject("/Contents")] = writer._add_object(content)
    with open(path, "wb") as file:
        writer.write(file)


work = tempfile.mkdtemp()
pdf = os.path.join(work, "book.pdf")
make_pdf(pdf)

MARKER = "ОТВЕЧАЙ ТОЛЬКО ПО КОНТЕКСТУ"
config = types.ModuleType("config")
config.WAY_FILE = pdf
config.TOKEN = "gigachat-key"
config.TOKEN_TG = "123456:telegram-token"
config.USERS_ID = [42]
config.PROMPT_TEXT = MARKER + "\nКонтекст: {context}\nВопрос: {input}\nОтвет:"
sys.modules["config"] = config

from langchain_core.language_models.chat_models import SimpleChatModel  # noqa: E402
import langchain_community.chat_models.gigachat as gigachat_models  # noqa: E402
import langchain_community.embeddings as embeddings  # noqa: E402


class HashEmbeddings:
    def __init__(self, **kwargs):
        pass

    def embed_documents(self, texts):
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        return self._vector(text)

    @staticmethod
    def _vector(text):
        vector = [0.0] * 64
        for word in text.lower().split():
            vector[sum(map(ord, word)) % 64] += 1.0
        return vector


class Recorder(SimpleChatModel):
    last: str = ""

    @property
    def _llm_type(self):
        return "recorder"

    def _call(self, messages, stop=None, run_manager=None, **kwargs):
        self.last = str(messages[-1].content)
        return "ответ модели"


recorder = Recorder()
gigachat_models.GigaChat = lambda **kwargs: recorder
embeddings.GigaChatEmbeddings = lambda **kwargs: HashEmbeddings()

try:
    import GIGA_RAG
    check("GIGA_RAG.py импортируется", True)
except Exception:
    check("GIGA_RAG.py импортируется", False, traceback.format_exc().strip().splitlines()[-1])
    GIGA_RAG = None

QUESTION = "What is a Trojan program?"


def ask(answer=None):
    bot = FakeBot()
    original = GIGA_RAG.qa_chain
    if answer is not None:
        class Chain:
            def invoke(self, query):
                if isinstance(answer, Exception):
                    raise answer
                return {"answer": answer}
        GIGA_RAG.qa_chain = Chain()
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            asyncio.run(GIGA_RAG.ivoke_ai(bot, 7, 42, QUESTION))
    finally:
        GIGA_RAG.qa_chain = original
    return bot, out.getvalue()


class FakeBot:
    def __init__(self, fail_edit=False):
        self.calls = []
        self.fail_edit = fail_edit

    async def edit_message_text(self, text, chat_id=None, message_id=None):
        if self.fail_edit:
            raise RuntimeError("message is not modified")
        self.calls.append(("edit", message_id, text))

    async def send_message(self, chat_id, text):
        self.calls.append(("send", chat_id, text))


class FakeMessage:
    def __init__(self, text, user_id=42):
        self.text = text
        self.from_user = types.SimpleNamespace(id=user_id)
        self.answers = []

    async def answer(self, text):
        self.answers.append(text)
        return types.SimpleNamespace(message_id=7)


class FakeThread:
    started = []

    def __init__(self, target, args, daemon):
        self.args = args

    def start(self):
        FakeThread.started.append(self.args)


if GIGA_RAG is not None:
    GIGA_RAG.Thread = FakeThread

    documents = GIGA_RAG.documents
    check("Документ разбит на фрагменты не длиннее 500 символов",
          len(documents) > 1 and all(len(d.page_content) <= 500 for d in documents), "фрагментов: %d" % len(documents))

    vector_retriever, bm25_retriever = GIGA_RAG.ensemble_retriever.retrievers
    check("Поиск гибридный: векторный (k=2) и BM25 (k=3), веса 0.4 и 0.6",
          bm25_retriever.k == 3 and vector_retriever.search_kwargs == {"k": 2}
          and list(GIGA_RAG.ensemble_retriever.weights) == [0.4, 0.6])

    result = GIGA_RAG.qa_chain.invoke({"input": QUESTION})
    sent = recorder.last
    check("Ответ модели лежит в answer", isinstance(result, dict) and result.get("answer") == "ответ модели",
          str(result)[:80] if not isinstance(result, dict) else str(sorted(result)))
    check("Цепочка возвращает найденный контекст", isinstance(result, dict) and len(result.get("context", [])) > 0)
    check("В промпт попадает найденный фрагмент документа", "A Trojan program disguises" in sent, sent.replace("\n", " ")[:100])
    check("Промпт из config доходит до модели", MARKER in sent and QUESTION in sent, sent.replace("\n", " ")[:100])

    bot, _ = ask()
    check("Весь путь: вопрос -> цепочка -> сообщение пользователю", bot.calls == [("edit", 7, "ответ модели")], str(bot.calls)[:80])

    bot, _ = ask("a" * 9000)
    check("Длинный текст без пробелов режется на 4000 и 4000 и 1000",
          [len(c[2]) for c in bot.calls] == [4000, 4000, 1000], str([len(c[2]) for c in bot.calls]))

    text = "\n\n".join("Paragraph %d. " % i + "a Trojan program hides inside a legitimate file and waits for the user to run it. " * 3 for i in range(60))
    bot, _ = ask(text)
    parts = [c[2] for c in bot.calls]
    check("Длинный ответ доставляется целиком частями не длиннее 4000",
          bot.calls[0][0] == "edit" and all(c[0] == "send" for c in bot.calls[1:])
          and all(0 < len(p) <= 4000 for p in parts) and "".join(text.split()) == "".join("".join(parts).split()),
          "частей: %d" % len(parts))

    bot, _ = ask("b" * 4000)
    check("Ответ ровно 4000 знаков уходит одним сообщением", len(bot.calls) == 1, "сообщений: %d" % len(bot.calls))
    bot, _ = ask("b" * 4001)
    check("Ответ 4001 знак делится на два сообщения", len(bot.calls) == 2, "сообщений: %d" % len(bot.calls))

    bot = FakeBot(fail_edit=True)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        asyncio.run(GIGA_RAG.send_answer(bot, 42, 7, "Текст"))
    check("Если правка сообщения не удалась, ответ уходит отдельным сообщением", bot.calls == [("send", 42, "Текст")], str(bot.calls)[:80])

    bot, log = ask(RuntimeError("модель недоступна"))
    check("Ошибка модели: пользователь получает сообщение об ошибке",
          bot.calls == [("edit", 7, "Не удалось получить ответ, попробуйте ещё раз")], str(bot.calls)[:80])
    check("Ошибка модели: трассировка напечатана в консоль", "модель недоступна" in log and "RuntimeError" in log)

    bot, _ = ask("   ")
    check("Пустой ответ модели заменяется сообщением", bot.calls == [("edit", 7, "Модель вернула пустой ответ")], str(bot.calls)[:80])

    message = FakeMessage(None)
    asyncio.run(GIGA_RAG.send_prompt(message))
    check("Нетекстовое сообщение: просьба прислать текст, к модели обращения нет",
          message.answers == ["Отправьте вопрос текстом"] and not FakeThread.started, str(message.answers))

    message = FakeMessage(QUESTION)
    asyncio.run(GIGA_RAG.send_prompt(message))
    check("Текстовое сообщение: «Загрузка ответа...» и поток с вопросом",
          message.answers == ["Загрузка ответа..."] and FakeThread.started == [(7, 42, QUESTION)], str(FakeThread.started))

    message = FakeMessage("/start")
    asyncio.run(GIGA_RAG.start(message))
    check("/start от пользователя из списка", message.answers == ["Отправьте запрос для работы с GigaCHAT:"], str(message.answers))

    message = FakeMessage("/start", user_id=99)
    asyncio.run(GIGA_RAG.start(message))
    check("/start от пользователя не из списка", message.answers == ["Отказано в доступе"], str(message.answers))

    handlers = GIGA_RAG.dp.message_handlers.handlers
    starts = [h for h in handlers if any(type(f.filter).__name__ == "Command" for f in h.filters)]
    check("/start зарегистрирован один раз, всего обработчиков два",
          len(starts) == 1 and starts[0].handler is GIGA_RAG.start and len(handlers) == 2,
          "обработчиков: %d" % len(handlers))

shutil.rmtree(work, ignore_errors=True)
failed = results.count(False)
print("RESULT pass=%d fail=%d" % (results.count(True), failed))
sys.exit(1 if failed else 0)
