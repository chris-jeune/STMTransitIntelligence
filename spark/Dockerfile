
FROM python:3.15-slim-bookworm

WORKDIR /app

# Install Java 17 for Spark
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        openjdk-17-jre-headless \
        ca-certificates \
        curl && \
    rm -rf /var/lib/apt/lists/*

ENV JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
ENV PYTHONUNBUFFERED=1

# Install shared project library and Spark dependencies
COPY libs/transit_core/ ./libs/transit_core/

RUN pip install --no-cache-dir ./libs/transit_core && \
    pip install --no-cache-dir \
        pyspark==3.5.9 \
        "pandas>=2.2,<3" \
        pyarrow \
        setuptools \
        requests

# Copy Spark jobs
COPY spark/ ./spark/

# Allow Spark jobs to import shared modules
ENV PYTHONPATH=/app/spark/static_gtfs:/app

# Install Hadoop AWS S3A connector for Hadoop 3.3.4
RUN mkdir -p /opt/spark-extra-jars && \
    curl -fsSL \
      https://repo.maven.apache.org/maven2/org/apache/hadoop/hadoop-aws/3.3.4/hadoop-aws-3.3.4.jar \
      -o /opt/spark-extra-jars/hadoop-aws.jar && \
    curl -fsSL \
      https://repo.maven.apache.org/maven2/com/amazonaws/aws-java-sdk-bundle/1.12.262/aws-java-sdk-bundle-1.12.262.jar \
      -o /opt/spark-extra-jars/aws-sdk.jar

# Load S3A libraries when Spark starts
# Use the EC2 instance role for S3 authentication
ENV PYSPARK_SUBMIT_ARGS="--jars /opt/spark-extra-jars/hadoop-aws.jar,/opt/spark-extra-jars/aws-sdk.jar --conf spark.hadoop.fs.s3a.aws.credentials.provider=com.amazonaws.auth.InstanceProfileCredentialsProvider pyspark-shell"
CMD ["python", "spark/batch/batch_job.py", "--help"]
