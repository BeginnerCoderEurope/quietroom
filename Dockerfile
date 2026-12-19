# QuietRoom all-in-one local Docker image (Ubuntu 24.04 + deal.II + Gmsh + Python + Web Studio)
# Build & run: docker compose up --build
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib

RUN apt-get update && apt-get install -y --no-install-recommends \
    libdeal.ii-dev \
    nlohmann-json3-dev \
    gmsh \
    cmake \
    g++ \
    python3 \
    python3-pip \
    python3-numpy \
    python3-scipy \
    python3-matplotlib \
    python3-jsonschema \
    python3-requests \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy source code, schemas, examples, and tests (large data/ stays mounted as a volume)
COPY pyproject.toml requirements.txt README.md ./
COPY quietroom_common ./quietroom_common
COPY schemas ./schemas
COPY examples ./examples
COPY perception ./perception
COPY meshing ./meshing
COPY solver ./solver
COPY rom ./rom
COPY optimization ./optimization
COPY app ./app
COPY tests ./tests

# Build the deal.II C++ Helmholtz solver inside the container
RUN cmake -S solver -B solver/build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build solver/build -j"$(nproc)"

# Install quietroom_common & tier packages in editable mode
RUN pip3 install --no-build-isolation --no-deps --break-system-packages -e .

EXPOSE 8765

CMD ["python3", "-m", "app.server", "--host", "0.0.0.0", "--port", "8765"]
