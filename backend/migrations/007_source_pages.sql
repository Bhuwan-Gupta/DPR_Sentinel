ALTER TABLE revision_document ADD COLUMN source_pages integer[] CHECK (
    source_pages IS NULL OR (
        array_ndims(source_pages) = 1 AND cardinality(source_pages) BETWEEN 1 AND 300
        AND array_position(source_pages, NULL) IS NULL
        AND 1 <= ALL(source_pages) AND 300 >= ALL(source_pages)
    )
);
