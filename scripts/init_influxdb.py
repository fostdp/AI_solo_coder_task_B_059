import influxdb_client
from influxdb_client.client.write_api import SYNCHRONOUS
import sys
sys.path.insert(0, '..')
from config.settings import INFLUXDB_URL, INFLUXDB_TOKEN, INFLUXDB_ORG, INFLUXDB_BUCKET

def init_influxdb():
    client = influxdb_client.InfluxDBClient(
        url=INFLUXDB_URL,
        token=INFLUXDB_TOKEN,
        org=INFLUXDB_ORG
    )
    
    buckets_api = client.buckets_api()
    
    try:
        existing_buckets = buckets_api.find_buckets().buckets
        bucket_exists = any(b.name == INFLUXDB_BUCKET for b in existing_buckets)
        
        if not bucket_exists:
            buckets_api.create_bucket(
                bucket_name=INFLUXDB_BUCKET,
                org=INFLUXDB_ORG,
                retention_rules=[{"type": "expire", "everySeconds": 30 * 24 * 60 * 60}]
            )
            print(f"Bucket '{INFLUXDB_BUCKET}' created successfully.")
        else:
            print(f"Bucket '{INFLUXDB_BUCKET}' already exists.")
            
    except Exception as e:
        print(f"Error: {e}")
        print("Please ensure InfluxDB is running and the token is correct.")
        sys.exit(1)
    
    client.close()
    print("InfluxDB initialization completed.")

if __name__ == "__main__":
    init_influxdb()
