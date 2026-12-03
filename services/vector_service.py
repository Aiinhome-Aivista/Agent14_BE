import os
import json
import traceback
import uuid
import chromadb
from chromadb.utils import embedding_functions

# Get the directory where ChromaDB data will be stored
CHROMADB_PATH = os.getenv("CHROMADB_PATH", "./chromadb_store")
# Make sure the directory is absolute if needed, or relative to cwd. Usually cwd is backend folder.
chroma_client = chromadb.PersistentClient(path=CHROMADB_PATH)

# Use default SentenceTransformer model for embeddings
default_ef = embedding_functions.SentenceTransformerEmbeddingFunction(model_name="all-MiniLM-L6-v2")

class VectorService:
    @staticmethod
    def store_semantic_chunks(unified_data: dict, all_csv_json: list):
        """
        Store semantic chunks (summaries) and CSV rows in ChromaDB.
        all_csv_json format:
        [
            {
                "filename": "file1.csv",
                "rows": [ { "col1": "val1", ... }, ... ]
            },
            ...
        ]
        """
        try:
            # We use a single collection for CSV data for simplicity
            collection_name = "csv_uploads"
            collection = chroma_client.get_or_create_collection(
                name=collection_name, 
                embedding_function=default_ef
            )
            
            documents = []
            metadatas = []
            ids = []

            # 1. Embed Summaries
            summary_keys = ["technical_summary", "contextual_summary", "geographical_context", "production_summary", "production_trends"]
            for key in summary_keys:
                text = unified_data.get(key, "")
                if text and text != "Failed to generate.":
                    documents.append(text)
                    metadatas.append({"type": "summary", "summary_type": key})
                    ids.append(str(uuid.uuid4()))

            # 2. Embed CSV Rows
            for file_data in all_csv_json:
                filename = file_data.get("filename", "unknown.csv")
                rows = file_data.get("rows", [])
                
                for idx, row in enumerate(rows):
                    # Convert row to a text string for embedding
                    doc_text = json.dumps(row, default=str)
                    documents.append(doc_text)
                    
                    # Store metadata (filename and row index)
                    metadatas.append({
                        "type": "csv_row",
                        "filename": filename,
                        "row_index": idx
                    })
                    
                    # Unique ID for the document
                    ids.append(str(uuid.uuid4()))
                    
            if documents:
                # Add to ChromaDB in batches if large, but for now we'll do one call
                # chromadb can handle decent sized batches, but let's chunk if > 5000
                batch_size = 5000
                for i in range(0, len(documents), batch_size):
                    collection.add(
                        documents=documents[i:i+batch_size],
                        metadatas=metadatas[i:i+batch_size],
                        ids=ids[i:i+batch_size]
                    )
                print(f"Stored {len(documents)} rows in ChromaDB collection '{collection_name}'")
            else:
                print("No documents to store in ChromaDB.")
                
        except Exception as e:
            print(f"Error storing CSV data in VectorService: {e}")
            traceback.print_exc()

