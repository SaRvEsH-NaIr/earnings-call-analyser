import os

from dotenv import load_dotenv
from google import genai
from qdrant_client import QdrantClient

load_dotenv()
reply = genai.Client().models.generate_content(
    model=os.environ["GEMINI_MODEL"], contents="Say OK"
)
print(reply.text)
qdrant = QdrantClient(url=os.environ["QDRANT_URL"], api_key=os.environ["QDRANT_API_KEY"])
print(qdrant.get_collections())