# doc-intel
**Running Instructions:**
docker compose --env-file .env -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml up -d
docker exec -it doc-intel-dev bash
**GPU + Docling VLM mode (Granite-Docling on NVIDIA GPU):**
docker compose --env-file .env -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose.gpu.yml -f docker/dev/docker-compose.vlm.yml up -d --build
docker exec -it doc-intel-dev python -c "import torch; print(torch.cuda.is_available())"
docker exec -it doc-intel-dev printenv DOCLING_IS_VLM
nvidia-smi -l 2
(Use the GPU overlay alone, without `docker-compose.vlm.yml`, for the standard pipeline on GPU. Drop both for CPU.)

**Alembic Commands:**
python -m alembic revision -m "message"
python -m alembic upgrade head
**Embedding Server:**
docker compose -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose-embed.yml --env-file .env up -d embed
docker logs -f doc-intel-embed