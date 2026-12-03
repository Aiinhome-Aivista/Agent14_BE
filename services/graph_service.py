import os
import json
import traceback
from arango import ArangoClient
from pyvis.network import Network
from .llm_deviation_service import LLMDeviationService

ARANGO_HOST = os.getenv("ARANGO_HOST", "http://157.173.221.226:8529")
ARANGO_DB = os.getenv("ARANGO_DB", "apea_kg")
ARANGO_USER = os.getenv("ARANGO_USER", "root")
ARANGO_PASSWORD = os.getenv("ARANGO_PASSWORD", "Aiinhome@2026")

class GraphService:
    @staticmethod
    def _get_arango_db():
        client = ArangoClient(hosts=ARANGO_HOST)
        sys_db = client.db('_system', username=ARANGO_USER, password=ARANGO_PASSWORD)
        
        if not sys_db.has_database(ARANGO_DB):
            sys_db.create_database(ARANGO_DB)
            
        db = client.db(ARANGO_DB, username=ARANGO_USER, password=ARANGO_PASSWORD)
        
        # Ensure collections exist
        if not db.has_collection("Entities"):
            db.create_collection("Entities")
        
        if not db.has_collection("Relationships"):
            db.create_collection("Relationships", edge=True)
            
        if not db.has_collection("AnalysisSummaries"):
            db.create_collection("AnalysisSummaries")
            
        return db

    @staticmethod
    def store_in_arangodb(unified_data: dict, all_csv_json: list):
        """
        Stores the extracted entities, relationships, summaries, and raw data in ArangoDB.
        """
        try:
            db = GraphService._get_arango_db()
            entity_collection = db.collection("Entities")
            rel_collection = db.collection("Relationships")
            summary_collection = db.collection("AnalysisSummaries")
            
            entities = unified_data.get("entities", [])
            relationships = unified_data.get("relationships", [])
            
            # Insert Summaries and Raw Data
            import uuid
            summary_doc = {
                "_key": str(uuid.uuid4()).replace("-", ""),
                "technical_summary": unified_data.get("technical_summary", ""),
                "contextual_summary": unified_data.get("contextual_summary", ""),
                "geographical_context": unified_data.get("geographical_context", ""),
                "production_summary": unified_data.get("production_summary", ""),
                "production_trends": unified_data.get("production_trends", ""),
                "raw_csv_data": all_csv_json
            }
            try:
                summary_collection.insert(summary_doc)
            except Exception as e:
                print(f"Error inserting summaries: {e}")
            
            # Insert Entities
            for entity in entities:
                # ArangoDB needs _key for unique id
                doc = dict(entity)
                doc["_key"] = str(entity.get("id")).replace(" ", "_").replace("-", "_").replace(".", "_")
                
                if not entity_collection.has(doc["_key"]):
                    try:
                        entity_collection.insert(doc)
                    except Exception as e:
                        print(f"Error inserting entity {doc['_key']}: {e}")
                        
            # Insert Relationships
            for rel in relationships:
                source_key = str(rel.get("source")).replace(" ", "_").replace("-", "_").replace(".", "_")
                target_key = str(rel.get("target")).replace(" ", "_").replace("-", "_").replace(".", "_")
                
                edge = dict(rel)
                edge["_from"] = f"Entities/{source_key}"
                edge["_to"] = f"Entities/{target_key}"
                
                # Check if edge already exists to prevent duplicates (simplified logic)
                try:
                    rel_collection.insert(edge)
                except Exception as e:
                    # Ignore unique constraint violations or errors on missing documents
                    pass
                    
        except Exception as e:
            print(f"Error storing Knowledge Graph in ArangoDB: {e}")
            traceback.print_exc()

    @staticmethod
    def generate_html_graph(kg_data: dict):
        """
        Generates an interactive HTML graph using PyVis and saves it to the graph folder.
        """
        try:
            # Create graph directory if it doesn't exist
            graph_dir = os.path.join(os.getcwd(), "graph")
            os.makedirs(graph_dir, exist_ok=True)
            
            output_path = os.path.join(graph_dir, "network.html")
            
            # Initialize PyVis network
            net = Network(height="750px", width="100%", bgcolor="#222222", font_color="white", directed=True)
            
            entities = kg_data.get("entities", [])
            relationships = kg_data.get("relationships", [])
            
            # Add nodes
            for entity in entities:
                node_id = str(entity.get("id"))
                label = str(entity.get("label", node_id))
                title = str(entity.get("type", ""))
                net.add_node(node_id, label=label, title=title)
                
            # Add edges
            for rel in relationships:
                source = str(rel.get("source"))
                target = str(rel.get("target"))
                label = str(rel.get("type", ""))
                title = str(rel.get("description", ""))
                
                # Make sure both source and target exist in nodes before adding edge
                if source in [str(e.get("id")) for e in entities] and target in [str(e.get("id")) for e in entities]:
                    net.add_edge(source, target, title=title, label=label)
            
            # Generate the HTML file
            # pyvis write_html handles it nicely
            net.write_html(output_path)
            print(f"HTML Graph successfully generated at: {output_path}")
            
        except Exception as e:
            print(f"Error generating HTML graph: {e}")
            traceback.print_exc()

    @staticmethod
    def store_and_generate_graph(unified_data: dict, all_csv_json: list):
        """
        Main orchestrator method for ArangoDB storage and PyVis graph generation.
        """
        print("Storing Knowledge Graph and Summaries in ArangoDB...")
        GraphService.store_in_arangodb(unified_data, all_csv_json)
        
        print("Generating HTML Visualization...")
        GraphService.generate_html_graph(unified_data)
        
        print("Graph processing complete.")
