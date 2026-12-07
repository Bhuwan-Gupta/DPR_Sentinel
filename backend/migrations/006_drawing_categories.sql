ALTER TABLE evidence_anchor ADD COLUMN drawing_category text
    CHECK (drawing_category IN ('station','annotation','callout','legend','schedule'));
