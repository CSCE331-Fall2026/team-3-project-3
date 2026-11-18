-- Convert status columns without refreshing nutrition facts from the CSV.
DO $$
DECLARE
    flag TEXT;
    flag_type REGTYPE;
    positive TEXT[];
    negative TEXT[];
    unexpected BOOLEAN;
BEGIN
    FOREACH flag IN ARRAY ARRAY[
        'is_eggs', 'is_fish', 'is_milk', 'is_peanuts', 'is_sesame',
        'is_shellfish', 'is_soybeans', 'is_tree_nuts', 'is_wheat', 'is_gluten_free'
    ]
    LOOP
        SELECT atttypid::regtype INTO flag_type
        FROM pg_attribute
        WHERE attrelid = 'nutritional_value'::regclass
          AND attname = flag AND NOT attisdropped;

        IF flag_type = 'boolean'::regtype THEN
            CONTINUE;
        ELSIF flag_type IS DISTINCT FROM 'text'::regtype THEN
            RAISE EXCEPTION 'Unexpected nutrition column type for %: %', flag, flag_type;
        END IF;

        IF flag = 'is_gluten_free' THEN
            positive := ARRAY['TRUE', 'YES', 'ESTIMATED_YES', 'CONTAINS', 'ESTIMATED_CONTAINS'];
            negative := ARRAY['FALSE', 'NO', 'ESTIMATED_NO', 'DOES_NOT_CONTAIN',
                              'ESTIMATED_DOES_NOT_CONTAIN'];
        ELSE
            positive := ARRAY['TRUE', 'CONTAINS', 'ESTIMATED_CONTAINS'];
            negative := ARRAY['FALSE', 'DOES_NOT_CONTAIN', 'ESTIMATED_DOES_NOT_CONTAIN'];
        END IF;

        EXECUTE format(
            'SELECT EXISTS (SELECT 1 FROM Nutritional_value
             WHERE upper(btrim(%I)) <> ALL ($1))', flag
        ) INTO unexpected USING positive || negative;
        IF unexpected THEN
            RAISE EXCEPTION 'Unrecognized status in nutrition column %', flag;
        END IF;

        EXECUTE format('ALTER TABLE Nutritional_value ALTER COLUMN %I DROP DEFAULT', flag);
        EXECUTE format(
            'ALTER TABLE Nutritional_value ALTER COLUMN %1$I TYPE BOOLEAN
             USING upper(btrim(%1$I)) = ANY (%2$L::text[])', flag, positive
        );
        EXECUTE format(
            'ALTER TABLE Nutritional_value ALTER COLUMN %I SET DEFAULT FALSE', flag
        );
    END LOOP;
END $$;
