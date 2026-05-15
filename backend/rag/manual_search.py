import os
import sys

# Adjust path to find the vector_db folder
current_dir = os.path.dirname(os.path.abspath(__file__))
# Assuming structure: backend/rag/manual_search.py -> backend/vector_db
DB_PATH = os.path.join(current_dir, "..", "vector_db", "chroma.sqlite3")

try:
    from langchain_chroma import Chroma
    from langchain_openai import OpenAIEmbeddings
except ImportError:
    print("Error: Missing libraries. Please run: pip install langchain-chroma langchain-openai")
    sys.exit(1)

# Initialize Embedding Function (Must match ingestion)
embedding_function = OpenAIEmbeddings(
    model="text-embedding-3-small",
    api_key=os.getenv("OPENAI_API_KEY")
)

def search_manual(brand: str, vehicle_key: str, question: str, top_k: int = 5):
    """
    Searches the Vector Database for relevant manual chunks.
    
    Args:
        brand (str): The car brand (e.g. "porsche") - used to select Collection.
        vehicle_key (str): The specific manual ID (e.g. "2011_Porsche_Cayenne").
        question (str): The user's query (expanded).
        top_k (int): Number of chunks to retrieve (Default 5, but Agent asks for 10).
    """
    
    collection_name = f"{brand.lower()}_manuals"
    
    if not os.path.exists(os.path.dirname(DB_PATH)):
        print(f"Error: DB path does not exist: {DB_PATH}")
        return []

    try:
        # Connect to the Vector DB
        vector_db = Chroma(
            persist_directory=os.path.dirname(DB_PATH),
            embedding_function=embedding_function,
            collection_name=collection_name
        )

        # Perform Similarity Search with Score
        # filter={"vehicle": ...} ensures we only look at THAT specific car's manual
        results = vector_db.similarity_search_with_score(
            question, 
            k=top_k,
            filter={"vehicle": vehicle_key}
        )

        chunks = []
        for doc, score in results:
            # Note: In Chroma, lower score is usually "closer/better", 
            # but for our re-ranker we just need the raw list.
            chunks.append({
                "text": doc.page_content,
                "page": doc.metadata.get("page", "Unknown"),
                "source": doc.metadata.get("source", "Unknown"),
                "score": score
            })

        return chunks

    except Exception as e:
        print(f"Vector Search Failed: {e}")
        return []