BEGIN TRANSACTION;
CREATE TABLE 'filtermate_db' ( "ogc_fid" INTEGER PRIMARY KEY AUTOINCREMENT, 'plugin_name' VARCHAR(255), '_created_at' DATE, '_updated_at' DATE, '_version' VARCHAR(255));
INSERT INTO "filtermate_db" VALUES(1,'FilterMate','2026-12-28 00:29:17','2026-12-28 00:29:17','1.6');
CREATE TABLE fm_favorites (
                        id TEXT PRIMARY KEY,
                        project_uuid TEXT NOT NULL,
                        name TEXT NOT NULL,
                        expression TEXT NOT NULL,
                        layer_name TEXT,
                        layer_id TEXT,
                        layer_provider TEXT,
                        description TEXT,
                        tags TEXT,
                        created_at TEXT,
                        updated_at TEXT,
                        use_count INTEGER DEFAULT 0,
                        last_used_at TEXT,
                        remote_layers TEXT,
                        spatial_config TEXT,
                        owner TEXT
                    );
INSERT INTO "fm_favorites" VALUES('e26844cf-3a04-4420-841c-98c55122fbea','b9adb184-220f-4576-b45a-3314377d72a3','Two quarters','"rank" < 2','quarters',NULL,'ogr','An apostrophe: l''été','["town"]','2026-12-28T00:29:26.644159','2026-12-28T00:29:26.644159',3,'2026-12-28T00:29:26.705373','{"buildings": {"expression": "\"code\" <> ''b3''", "feature_count": 23}}',NULL,'root');
INSERT INTO "fm_favorites" VALUES('0f06726d-2ac9-4a6e-a474-25b86a86d17f','b9adb184-220f-4576-b45a-3314377d72a3','Quarter 5','"nom" = ''q5''','quarters',NULL,'ogr','',NULL,'2026-12-28T00:29:26.721315','2026-12-28T00:29:26.721315',0,NULL,NULL,NULL,'root');
INSERT INTO "fm_favorites" VALUES('d58ea596-a49d-4b12-9991-0dbeeb13ed2d','b9adb184-220f-4576-b45a-3314377d72a3','Everywhere','"rank" > 3','quarters',NULL,'ogr','',NULL,'2026-12-28T00:29:26.736845','2026-12-28T00:29:26.736845',0,NULL,NULL,NULL,'root');
INSERT INTO "fm_favorites" VALUES('be225ced-c866-495e-b15d-dff2e904656d','00000000-0000-0000-0000-000000000000','Everywhere (Global)','"rank" > 3','quarters',NULL,'ogr','',NULL,'2026-12-28T00:29:26.760266','2026-12-28T00:29:26.760266',0,NULL,NULL,NULL,'root');
CREATE TABLE fm_favorites_project_files (
                    project_uuid TEXT PRIMARY KEY,
                    file_ids TEXT NOT NULL,
                    updated_at TEXT
                );
INSERT INTO "fm_favorites_project_files" VALUES('b9adb184-220f-4576-b45a-3314377d72a3','["0f06726d-2ac9-4a6e-a474-25b86a86d17f", "d58ea596-a49d-4b12-9991-0dbeeb13ed2d", "e26844cf-3a04-4420-841c-98c55122fbea"]','2026-12-28T00:29:33.156339');
CREATE TABLE fm_project_layers_properties (
                id VARYING CHARACTER(255) NOT NULL PRIMARY KEY,
                _updated_at DATETIME NOT NULL,
                fk_project VARYING CHARACTER(255) NOT NULL,
                layer_id VARYING CHARACTER(255) NOT NULL,
                meta_type VARYING CHARACTER(255) NOT NULL,
                meta_key VARYING CHARACTER(255) NOT NULL,
                meta_value TEXT NOT NULL,
                FOREIGN KEY (fk_project) REFERENCES fm_projects(project_id),
                CONSTRAINT property_unicity
                UNIQUE(fk_project, layer_id, meta_type, meta_key) ON CONFLICT REPLACE
            );
INSERT INTO "fm_project_layers_properties" VALUES('v2-48bdca42-a833-4c10-a680-ce4c2b278adc','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_geometry_type','GeometryType.Polygon');
INSERT INTO "fm_project_layers_properties" VALUES('v2-064bb61c-70ce-4c02-b75e-2c1646490e59','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_name','buildings');
INSERT INTO "fm_project_layers_properties" VALUES('v2-833e6676-035e-47b5-b5b6-3a19aa29b702','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_table_name','');
INSERT INTO "fm_project_layers_properties" VALUES('v2-644ee08e-ee96-4f94-9ac5-d2e75d48c3c7','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_id','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d');
INSERT INTO "fm_project_layers_properties" VALUES('v2-d3cf264b-9363-4934-b899-9b31aa5bd965','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_schema','NULL');
INSERT INTO "fm_project_layers_properties" VALUES('v2-a87228af-150f-43ac-8674-e33d55123731','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','is_already_subset','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-1c53c772-cf66-4a89-8a87-3e2accc7582a','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_provider_type','spatialite');
INSERT INTO "fm_project_layers_properties" VALUES('v2-9f2bc1ed-d561-49d1-8810-a4d3e06600ca','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_crs_authid','EPSG:2154');
INSERT INTO "fm_project_layers_properties" VALUES('v2-f75bf58b-5813-4c68-8989-255b7911e001','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','primary_key_name','fid');
INSERT INTO "fm_project_layers_properties" VALUES('v2-4712ed98-81f6-4232-9c77-aa201a298148','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','primary_key_idx','0');
INSERT INTO "fm_project_layers_properties" VALUES('v2-f61c81ba-abf7-4987-8e8a-c01c9b3e04bd','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','primary_key_type','Integer64');
INSERT INTO "fm_project_layers_properties" VALUES('v2-2e0551a9-225b-4539-9d63-9102e2964e00','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','layer_geometry_field','geom');
INSERT INTO "fm_project_layers_properties" VALUES('v2-85a805d3-200c-4999-bd85-9673a70d9ebc','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','primary_key_is_numeric','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-ceefb7f3-d7bf-471d-870c-62ce6800764d','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','is_current_layer','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-a8467647-1725-42e1-a880-0adb3d1610f3','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','postgresql_connection_available','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-9c2720c5-b626-4c84-b796-b1a03fc9efca','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','infos','psycopg2_connection_available','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-3bf7a628-abf0-48ef-b68c-0a65ff23e02d','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','is_changing_all_layer_properties','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c2db8399-0bdf-4050-86f6-ea9908ecda0b','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','is_tracking','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-d5e466f6-e7e8-4fd4-8e83-7ec40cf1ade6','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','is_selecting','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-0543909f-5d5c-4f8a-97c9-1e58f4a7e188','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','is_linking','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c644b41d-cc06-40dd-b8f1-a4a3d53ccc3f','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','current_exploring_groupbox','single_selection');
INSERT INTO "fm_project_layers_properties" VALUES('v2-47ccf970-29d1-4f04-88e0-5b4cf23cf87b','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','multiple_selection_expression','"code"');
INSERT INTO "fm_project_layers_properties" VALUES('v2-a7179cc3-69a6-4a59-ac87-9fe75c2d3408','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','custom_selection_expression','"code"');
INSERT INTO "fm_project_layers_properties" VALUES('v2-28078392-20c0-40ad-9f99-1a9c1962d6fe','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','has_layers_to_filter','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-46601c0e-349f-47e4-b1e5-c5bea710af4c','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','layers_to_filter','[]');
INSERT INTO "fm_project_layers_properties" VALUES('v2-f773b0d2-e43a-4ba1-ac52-727922e49513','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','has_combine_operator','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-d2b23fb2-0b5e-404a-a044-552ef26d523c','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','source_layer_combine_operator','AND');
INSERT INTO "fm_project_layers_properties" VALUES('v2-f88599c6-99bf-4585-b447-0b45fdf910e8','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','other_layers_combine_operator','AND');
INSERT INTO "fm_project_layers_properties" VALUES('v2-8f0975a2-8f72-44c6-8963-d96de3ae7999','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','has_geometric_predicates','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-3316294f-c3f0-4303-9028-052805fe1ae2','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','geometric_predicates','[]');
INSERT INTO "fm_project_layers_properties" VALUES('v2-ed015c65-c316-405d-bc3c-696a54efe744','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','use_centroids_source_layer','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-5384a778-08ba-481a-ad81-dcfdecc598dc','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','use_centroids_distant_layers','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-2defa397-1daa-4ce5-b23a-7b78a3846207','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','has_buffer_value','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-39549859-369a-4df5-92e8-003fcbbf8533','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','buffer_value','0.0');
INSERT INTO "fm_project_layers_properties" VALUES('v2-b11eed32-42cc-46a9-893f-cd6b68c8fa9e','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','buffer_value_property','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-cc96358a-ef11-4cee-8fec-54741eaccc42','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','buffer_value_expression','');
INSERT INTO "fm_project_layers_properties" VALUES('v2-60feb9b6-3fec-43aa-aa3f-d6110e58c8f3','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','has_buffer_type','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-efbe9747-aae4-4427-b648-abec5cd738aa','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','buffer_type','Round');
INSERT INTO "fm_project_layers_properties" VALUES('v2-715ed8d3-d8f0-4a3c-89c8-5ce60990146f','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','buffer_segments','5');
INSERT INTO "fm_project_layers_properties" VALUES('v2-90c07269-28e5-4dab-9709-be9e73cb626d','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','has_simplify_tolerance','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-ae3ef7e0-dfbd-44d4-8474-89b6928b97ad','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','filtering','simplify_tolerance','0.0');
INSERT INTO "fm_project_layers_properties" VALUES('v2-281c30b7-ff1c-4725-8b5a-9d1e8ff283d2','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_geometry_type','GeometryType.Polygon');
INSERT INTO "fm_project_layers_properties" VALUES('v2-7c12aa7d-965b-48f4-8a1d-e7577307dc59','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_name','quarters');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c105c668-6a77-49f9-b34b-e9739356761e','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_table_name','');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c95df9da-f657-493a-9e35-ba98c972c06e','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_id','quarters_049d82a5_727e_42df_84ff_4e13183d77e4');
INSERT INTO "fm_project_layers_properties" VALUES('v2-1eab7d0d-8ed2-438f-8b83-3b453de3d586','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_schema','NULL');
INSERT INTO "fm_project_layers_properties" VALUES('v2-5cefd478-c5d1-4197-a49a-1f75c24c7452','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','is_already_subset','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-d4359e47-36c8-4b6a-9954-e8ec3ed17aa3','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_provider_type','spatialite');
INSERT INTO "fm_project_layers_properties" VALUES('v2-4e31cc19-0eb9-48f2-94ff-5b911e6efb1b','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_crs_authid','EPSG:2154');
INSERT INTO "fm_project_layers_properties" VALUES('v2-999e6578-6340-4d85-8cf6-b724c1a94b2a','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','primary_key_name','fid');
INSERT INTO "fm_project_layers_properties" VALUES('v2-d62a4daf-ea3a-4982-898f-359fd00bf76f','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','primary_key_idx','0');
INSERT INTO "fm_project_layers_properties" VALUES('v2-a34bb759-07f6-4dd7-b439-fbd53a5379b0','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','primary_key_type','Integer64');
INSERT INTO "fm_project_layers_properties" VALUES('v2-819bf840-526a-431f-8702-36518cb84578','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','layer_geometry_field','geom');
INSERT INTO "fm_project_layers_properties" VALUES('v2-0f069649-751d-4edc-a61b-72f4e81ec23e','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','primary_key_is_numeric','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-35088cbc-199d-491c-858d-34f07e355409','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','is_current_layer','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-7eb05fdf-dc5e-48b8-ad33-9275b2823fe8','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','postgresql_connection_available','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-420477dc-223b-43f9-bbc0-913c247f7a3e','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','infos','psycopg2_connection_available','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c133d008-ecb7-413b-8082-ffafe9ba83b6','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','is_changing_all_layer_properties','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-48e15e7e-b6cb-4ba7-a0c1-9d796b637f7b','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','is_tracking','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-579af06d-4683-4f81-950b-5dccc3272553','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','is_selecting','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-556feac2-535d-4294-bf44-db274c6e8f3f','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','multiple_selection_expression','"nom"');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c26e308d-03e2-4b29-a1cd-2053ebc06ac0','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','has_combine_operator','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-4ddcedc9-f365-436b-a52e-fc1c75cb247c','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','source_layer_combine_operator','AND');
INSERT INTO "fm_project_layers_properties" VALUES('v2-84fd2d31-4d08-46ed-ad11-c946b6564f62','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','other_layers_combine_operator','AND');
INSERT INTO "fm_project_layers_properties" VALUES('v2-fff76ab1-5a49-4e43-aa15-ff3db82b0953','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','use_centroids_source_layer','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-456190bb-33f8-4020-a71d-c50dc9567387','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','use_centroids_distant_layers','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-b65dbf7a-f5e2-458f-8caf-b3897c3e892b','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','buffer_value_property','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-18a40097-ec78-4499-a379-065c87e8a7a6','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','buffer_value_expression','');
INSERT INTO "fm_project_layers_properties" VALUES('v2-046654bd-ca7f-4830-bea0-b5d4a978d68c','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','buffer_type','Round');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c041000a-b634-4c6d-8c17-a0e91c12c676','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','buffer_segments','5');
INSERT INTO "fm_project_layers_properties" VALUES('v2-c5a1013d-ed71-486c-bd01-c7574aa42c95','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','has_simplify_tolerance','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-5608e5ea-06f1-49ac-9192-f331f35c77ff','2026-12-28 00:29:19','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','simplify_tolerance','0.0');
INSERT INTO "fm_project_layers_properties" VALUES('v2-9bcb91e6-c8bf-4c2e-a49d-c4a7df8d2e1e','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','current_exploring_groupbox','custom_selection');
INSERT INTO "fm_project_layers_properties" VALUES('v2-b8a6c106-f4a5-490f-a746-71ae3fc414e8','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','single_selection_expression','nom');
INSERT INTO "fm_project_layers_properties" VALUES('v2-76abb4f3-e54e-4ad1-a43a-ae1ec46998bf','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','is_linking','False');
INSERT INTO "fm_project_layers_properties" VALUES('v2-0fe37f86-d15c-492a-b8f1-d74e8ba29635','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','layers_to_filter','["buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d"]');
INSERT INTO "fm_project_layers_properties" VALUES('v2-75419fee-2e6f-4aaa-ab30-4a982f8905f7','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','geometric_predicates','["Intersect"]');
INSERT INTO "fm_project_layers_properties" VALUES('v2-44e00d9e-efa9-46b3-97ed-ab2712abb8a5','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','buffer_value','25.0');
INSERT INTO "fm_project_layers_properties" VALUES('v2-30cdf9ed-f9c1-4792-a716-3b58a8838f87','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','has_layers_to_filter','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-b94d8642-f6d4-4976-958e-31ead4efa929','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','has_geometric_predicates','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-9ec20af1-bd64-4ad4-8e3c-52e183455bef','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','has_buffer_value','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-140a8366-97c9-4dba-8ceb-ad8fd2f73612','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','filtering','has_buffer_type','True');
INSERT INTO "fm_project_layers_properties" VALUES('v2-5956edf1-79ac-4129-9110-1962469e755f','2026-12-28 00:29:24','b9adb184-220f-4576-b45a-3314377d72a3','buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d','exploring','single_selection_expression','code');
INSERT INTO "fm_project_layers_properties" VALUES('v2-58d28e8c-5d2a-4da4-90a9-9cf936da7cf0','2026-12-28 00:29:30','b9adb184-220f-4576-b45a-3314377d72a3','quarters_049d82a5_727e_42df_84ff_4e13183d77e4','exploring','custom_selection_expression','"rank" < 2');
CREATE TABLE fm_projects (
                project_id VARYING CHARACTER(255) NOT NULL PRIMARY KEY,
                _created_at DATETIME NOT NULL,
                _updated_at DATETIME NOT NULL,
                project_name VARYING CHARACTER(255) NOT NULL,
                project_path VARYING CHARACTER(255) NOT NULL,
                project_settings TEXT NOT NULL
            );
INSERT INTO "fm_projects" VALUES('b9adb184-220f-4576-b45a-3314377d72a3','2026-12-28 00:29:17','2026-12-28 00:29:25','town.qgs','{WORK}','{"_hidden": true, "EXPORTING": {"HAS_LAYERS_TO_EXPORT": true, "LAYERS_TO_EXPORT": ["quarters_049d82a5_727e_42df_84ff_4e13183d77e4", "buildings_f7bc43fc_fe14_42a3_87c1_8a00e39c165d"], "HAS_PROJECTION_TO_EXPORT": true, "PROJECTION_TO_EXPORT": "EPSG:4326", "HAS_STYLES_TO_EXPORT": true, "STYLES_TO_EXPORT": "SLD", "HAS_DATATYPE_TO_EXPORT": true, "DATATYPE_TO_EXPORT": "GPKG", "HAS_OUTPUT_FOLDER_TO_EXPORT": false, "OUTPUT_FOLDER_TO_EXPORT": "", "HAS_ZIP_TO_EXPORT": false, "ZIP_TO_EXPORT": "", "BATCH_OUTPUT_FOLDER": false, "BATCH_ZIP": false}, "OPTIONS": {"LAYERS": {"LINK_LEGEND_LAYERS_AND_CURRENT_LAYER_FLAG": true, "DEFAULT_IS_LINKING": {"value": true, "description": "Default state of the ''Link exploring widgets'' button for all layers"}, "LAYER_PROPERTIES_COUNT": 35, "FEATURE_COUNT_LIMIT": 10000}, "PROJECT_ID": "", "PROJECT_PATH": "", "PROJECT_SQLITE_PATH": "", "ACTIVE_POSTGRESQL": "", "IS_ACTIVE_POSTGRESQL": false}, "layers": []}');
INSERT INTO "fm_projects" VALUES('00000000-0000-0000-0000-000000000000','2026-12-28 00:29:26','2026-12-28 00:29:26','__GLOBAL__','__GLOBAL_FAVORITES__','{}');
CREATE TABLE fm_subset_history (
                id VARYING CHARACTER(255) NOT NULL PRIMARY KEY,
                _updated_at DATETIME NOT NULL,
                fk_project VARYING CHARACTER(255) NOT NULL,
                layer_id VARYING CHARACTER(255) NOT NULL,
                layer_source_id VARYING CHARACTER(255) NOT NULL,
                seq_order INTEGER NOT NULL,
                subset_string TEXT NOT NULL,
                FOREIGN KEY (fk_project) REFERENCES fm_projects(project_id)
            );
CREATE TABLE geometry_columns (     f_table_name VARCHAR,      f_geometry_column VARCHAR,      geometry_type INTEGER,      coord_dimension INTEGER,      srid INTEGER,     geometry_format VARCHAR );
CREATE TABLE spatial_ref_sys        (     srid INTEGER UNIQUE,     auth_name TEXT,     auth_srid TEXT,     srtext TEXT);
CREATE INDEX idx_layer_properties_lookup
            ON fm_project_layers_properties(fk_project, layer_id, meta_type);
CREATE INDEX idx_layer_properties_by_project
            ON fm_project_layers_properties(fk_project);
CREATE INDEX idx_subset_history_by_project
            ON fm_subset_history(fk_project, layer_id);
CREATE INDEX idx_favorites_project
                    ON fm_favorites(project_uuid)
                ;
CREATE INDEX idx_favorites_project_name
                ON fm_favorites(project_uuid, name)
            ;
CREATE INDEX idx_favorites_owner
                ON fm_favorites(project_uuid, owner)
                WHERE owner IS NOT NULL
            ;
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('filtermate_db',1);
COMMIT;
