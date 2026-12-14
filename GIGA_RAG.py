import string, logging, nest_asyncio, asyncio, traceback
from   langchain_community.chat_models.gigachat import GigaChat
from   langchain_community.retrievers           import BM25Retriever
from   langchain.retrievers.ensemble            import EnsembleRetriever
from   langchain_community.document_loaders     import PyPDFLoader
from   langchain.text_splitter                  import RecursiveCharacterTextSplitter
from   chromadb.config                          import Settings
from   langchain_community.vectorstores         import Chroma
from   langchain_community.embeddings           import GigaChatEmbeddings
from   langchain.chains                         import create_retrieval_chain
from   langchain.chains.combine_documents       import create_stuff_documents_chain
from   langchain_core.prompts                   import ChatPromptTemplate
from   config                                   import WAY_FILE, TOKEN, PROMPT_TEXT, TOKEN_TG, USERS_ID
from   aiogram                                  import Bot, Dispatcher, executor, types
from   aiogram.contrib.fsm_storage.memory       import MemoryStorage
from   aiogram.contrib.middlewares.logging      import LoggingMiddleware
from   threading                                import Thread
nest_asyncio.apply()

documents = PyPDFLoader(WAY_FILE).load()
documents = RecursiveCharacterTextSplitter(
    chunk_size=500,
    chunk_overlap=200,
).split_documents(documents)

embeddings = GigaChatEmbeddings(credentials=TOKEN)

db = Chroma.from_documents(
    documents,
    embeddings,
    client_settings=Settings(anonymized_telemetry=False),)

llm = GigaChat(credentials=TOKEN)
document_chain = create_stuff_documents_chain(llm=llm, prompt=ChatPromptTemplate.from_template(PROMPT_TEXT))

bm25_retriever = BM25Retriever.from_documents(
    documents=documents,
    preprocess_func=lambda s: s.lower().translate(str.maketrans('', '', string.punctuation)).split(" "),
    k=3,)

ensemble_retriever = EnsembleRetriever(
    retrievers=[db.as_retriever(search_kwargs={"k": 2}), bm25_retriever],
    weights=[0.4, 0.6],)

qa_chain = create_retrieval_chain(ensemble_retriever, document_chain)

bot = Bot(token=TOKEN_TG)
dp  = Dispatcher(bot, storage=MemoryStorage())
dp.middleware.setup(LoggingMiddleware())

logging.basicConfig(level=logging.INFO)

def split_answer(text, size=4000):
    parts = []
    while len(text) > size:
        cut = text.rfind('\n', 0, size)
        if cut < size // 2:
            cut = text.rfind(' ', 0, size)
        if cut < size // 2:
            cut = size
        parts.append(text[:cut])
        text = text[cut:].lstrip()
    parts.append(text)
    return parts

async def send_answer(bot, user_id, id_message, text):
    text = text.strip() or "Модель вернула пустой ответ"
    parts = split_answer(text)
    try:
        await bot.edit_message_text(parts[0], chat_id=user_id, message_id=id_message)
    except Exception:
        await bot.send_message(user_id, parts[0])
    for part in parts[1:]:
        await asyncio.sleep(1)
        await bot.send_message(user_id, part)

try:
    async def ivoke_ai(bot, id_message, user_id, question):
        result = {'answer': "Не удалось получить ответ, попробуйте ещё раз"}
        try:
            result = qa_chain.invoke({"input": question})
        except Exception:
            print(traceback.format_exc(), '\nDATA: {0}\n\n'.format(id_message, question), 'ivoke_ai\n\n')
        await send_answer(bot, user_id, id_message, str(result['answer']))

    def ivoke_ai_start(id_message, user_id, question):
        try:
            bot = Bot(token=TOKEN_TG)

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            loop.run_until_complete(ivoke_ai(bot, id_message, user_id, question))
            loop.run_until_complete(bot.close())

        except Exception:
            print(traceback.format_exc(), '\nDATA: {0}\n\n'.format(id_message, question), 'ivoke_ai_start\n\n')

    @dp.message_handler(commands="start")
    async def start(message: types.Message):
        try:
            if message.from_user.id in USERS_ID:
                await message.answer('Отправьте запрос для работы с GigaCHAT:')
            else:
                await message.answer('Отказано в доступе')

        except Exception:
            print(traceback.format_exc(), '\nDATA: {0}\n\n'.format(message), 'start\n\n')

    @dp.message_handler(lambda message: message.from_user.id in USERS_ID)
    async def send_prompt(message: types.Message):
        try:
            if not message.text:
                await message.answer('Отправьте вопрос текстом')
                return
            msg = await message.answer("Загрузка ответа...")
            Thread(target=ivoke_ai_start, args=(msg.message_id, message.from_user.id, message.text,), daemon=True).start()

        except Exception:
            print(traceback.format_exc(), '\nDATA: {0}\n\n'.format(message), 'send_prompt\n\n')

except Exception:
    print(traceback.format_exc(), "ALL")

if __name__ == "__main__":
    print("START")
    executor.start_polling(dp, skip_updates=True)