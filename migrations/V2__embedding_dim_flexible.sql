-- V2：向量维度跟随 embedding 模型可配（不再与 vector(256) 绑死）
-- pgvector 的 HNSW 索引要求列有固定维度，因此先移除该索引；
-- 当固定了 embedding 模型维度后，可执行 scripts/l4-embedding-index.sh 重建对应维度的 HNSW 索引。
DROP INDEX IF EXISTS l4.idx_chunks_embedding_hnsw;
ALTER TABLE l4.chunks
    ALTER COLUMN embedding TYPE public.vector USING embedding::public.vector;
