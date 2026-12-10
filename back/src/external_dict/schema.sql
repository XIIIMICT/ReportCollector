CREATE TABLE dict.client_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT client_types_name_key UNIQUE (name),
    CONSTRAINT client_types_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.client_types IS 'Справочник "Типы клиентов"';
COMMENT ON COLUMN dict.client_types.id IS 'ID типа клиента';
COMMENT ON COLUMN dict.client_types."name" IS 'Наименование';
COMMENT ON COLUMN dict.client_types.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.client_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.client_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.clusters (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT clusters_code_key UNIQUE (code),
    CONSTRAINT clusters_name_key UNIQUE (name),
    CONSTRAINT clusters_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.clusters IS 'Справочник "Кластеры"';
COMMENT ON COLUMN dict.clusters.id IS 'ID кластера';
COMMENT ON COLUMN dict.clusters.code IS 'Код';
COMMENT ON COLUMN dict.clusters."name" IS 'Наименование';
COMMENT ON COLUMN dict.clusters.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.clusters.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.clusters.deleted_at IS 'Время удаления';

CREATE TABLE dict.counterpart_statuses (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    dadata_code text NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT org_status_code_key UNIQUE (dadata_code),
    CONSTRAINT org_status_name_key UNIQUE (name),
    CONSTRAINT org_status_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.counterpart_statuses IS 'Справочник "Статусы организаций" (на основе DaData)';
COMMENT ON COLUMN dict.counterpart_statuses.id IS 'ID статуса организаций';
COMMENT ON COLUMN dict.counterpart_statuses.dadata_code IS 'Текстовое обозначение в DaData';
COMMENT ON COLUMN dict.counterpart_statuses."name" IS 'Наименование';
COMMENT ON COLUMN dict.counterpart_statuses.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.counterpart_statuses.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.counterpart_statuses.deleted_at IS 'Время удаления';

CREATE TABLE dict.countries (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    alpha2 varchar(2) NOT NULL,
    alpha3 varchar(3) NOT NULL,
    sng bool DEFAULT false NOT NULL,
    ts bool DEFAULT false NOT NULL,
    brics bool DEFAULT false NOT NULL,
    eu bool DEFAULT false NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT countries_alpha2_unique UNIQUE (alpha2),
    CONSTRAINT countries_alpha3_unique UNIQUE (alpha3),
    CONSTRAINT countries_fullname_unique UNIQUE (fullname),
    CONSTRAINT countries_pk PRIMARY KEY (id),
    CONSTRAINT countries_shortname_unique UNIQUE (shortname)
);
COMMENT ON TABLE dict.countries IS 'Справочник "Страны мира"';
COMMENT ON COLUMN dict.countries.id IS 'ID страны';
COMMENT ON COLUMN dict.countries.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.countries.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.countries.alpha2 IS 'Альфа-2 код';
COMMENT ON COLUMN dict.countries.alpha3 IS 'Альфа-3 код';
COMMENT ON COLUMN dict.countries.sng IS 'Членство в СНГ';
COMMENT ON COLUMN dict.countries.ts IS 'Членство в ТС (ЕАЭС)';
COMMENT ON COLUMN dict.countries.brics IS 'Членство в БРИКС';
COMMENT ON COLUMN dict.countries.eu IS 'Членство в ЕС';
COMMENT ON COLUMN dict.countries.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.countries.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.countries.deleted_at IS 'Время удаления';

CREATE TABLE dict.currencies (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    num_code varchar(3) NOT NULL,
    str_code varchar(3) NOT NULL,
    shortname text NULL,
    fullname text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT currencies_num_code_key UNIQUE (num_code),
    CONSTRAINT currencies_pkey PRIMARY KEY (id),
    CONSTRAINT currencies_shortname_key UNIQUE (shortname),
    CONSTRAINT currencies_str_code_key UNIQUE (str_code)
);
COMMENT ON TABLE dict.currencies IS 'Справочник "Валюты"';
COMMENT ON COLUMN dict.currencies.id IS 'ID валюты';
COMMENT ON COLUMN dict.currencies.num_code IS 'Числовой код ОКВ';
COMMENT ON COLUMN dict.currencies.str_code IS 'Буквенный код ОКВ';
COMMENT ON COLUMN dict.currencies.shortname IS 'Краткое наименование (наше внутреннее, для отображения на дашбордах; не связано с классификатором)';
COMMENT ON COLUMN dict.currencies.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.currencies.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.currencies.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.currencies.deleted_at IS 'Время удаления';

CREATE TABLE dict.districts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT districts_code_unique UNIQUE (shortname),
    CONSTRAINT districts_name_unique UNIQUE (fullname),
    CONSTRAINT districts_pk PRIMARY KEY (id)
);
COMMENT ON TABLE dict.districts IS 'Справочник "Федеральные округа РФ"';
COMMENT ON COLUMN dict.districts.id IS 'ID округа';
COMMENT ON COLUMN dict.districts.shortname IS 'Краткое наименование (аббревиатура)';
COMMENT ON COLUMN dict.districts.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.districts.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.districts.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.districts.deleted_at IS 'Время удаления';

CREATE TABLE dict.holdings (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code varchar(4) NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT holdings_code_unique UNIQUE (code),
    CONSTRAINT holdings_name_unique UNIQUE (name),
    CONSTRAINT holdings_pk PRIMARY KEY (id)
);
COMMENT ON TABLE dict.holdings IS 'Справочник "Холдинги"';
COMMENT ON COLUMN dict.holdings.id IS 'ID холдинга';
COMMENT ON COLUMN dict.holdings.code IS 'Код';
COMMENT ON COLUMN dict.holdings."name" IS 'Наименование';
COMMENT ON COLUMN dict.holdings.created_at IS 'Время создания';
COMMENT ON COLUMN dict.holdings.updated_at IS 'Время обновления';
COMMENT ON COLUMN dict.holdings.deleted_at IS 'Время удаления';

CREATE TABLE dict.incoterms (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT incoterms_code_key UNIQUE (code),
    CONSTRAINT incoterms_types_name_key UNIQUE (name),
    CONSTRAINT incoterms_types_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.incoterms IS 'Справочник "Условия поставки"';
COMMENT ON COLUMN dict.incoterms.id IS 'ID условия поставки';
COMMENT ON COLUMN dict.incoterms.code IS 'Код';
COMMENT ON COLUMN dict.incoterms."name" IS 'Наименование';
COMMENT ON COLUMN dict.incoterms.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.incoterms.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.incoterms.deleted_at IS 'Время удаления';

CREATE TABLE dict.mappings (
    standard_id uuid NULL,
    object_type varchar(255) NOT NULL,
    source_id varchar(255) NOT NULL,
    source_name text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT mappings_uk UNIQUE (object_type, source_id, source_name)
);
COMMENT ON TABLE dict.mappings IS 'Таблица мэппингов';
COMMENT ON COLUMN dict.mappings.standard_id IS 'Эталонный ID объекта/записи';
COMMENT ON COLUMN dict.mappings.object_type IS 'Тип объекта';
COMMENT ON COLUMN dict.mappings.source_id IS 'ID объекта в источнике';
COMMENT ON COLUMN dict.mappings.source_name IS 'Код источника (актив, Галактика и т. д.)';
COMMENT ON COLUMN dict.mappings.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.mappings.deleted_at IS 'Время удаления';

CREATE TABLE dict.markets (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    parent_id uuid NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT markets_name_key UNIQUE (name),
    CONSTRAINT markets_pkey PRIMARY KEY (id),
    CONSTRAINT markets_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES dict.markets(id)
);
COMMENT ON TABLE dict.markets IS 'Справочник "Рынки сбыта"';
COMMENT ON COLUMN dict.markets.id IS 'ID рынка сбыта';
COMMENT ON COLUMN dict.markets.parent_id IS 'ID рынка сбыта уровнем выше';
COMMENT ON COLUMN dict.markets."name" IS 'Наименование';
COMMENT ON COLUMN dict.markets.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.markets.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.markets.deleted_at IS 'Время удаления';

CREATE TABLE dict.org_branches (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT org_branches_name_key UNIQUE (name),
    CONSTRAINT org_branches_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.org_branches IS 'Справочник "Ветки организаций"';
COMMENT ON COLUMN dict.org_branches.id IS 'ID ветки организации';
COMMENT ON COLUMN dict.org_branches."name" IS 'Наименование';
COMMENT ON COLUMN dict.org_branches.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.org_branches.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.org_branches.deleted_at IS 'Время удаления';

CREATE TABLE dict.org_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT org_types_name_key UNIQUE (name),
    CONSTRAINT org_types_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.org_types IS 'Справочник "Типы организаций"';
COMMENT ON COLUMN dict.org_types.id IS 'ID типа организации';
COMMENT ON COLUMN dict.org_types."name" IS 'Наименование';
COMMENT ON COLUMN dict.org_types.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.org_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.org_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.packaging_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT packaging_types_code_key UNIQUE (code),
    CONSTRAINT packaging_types_name_key UNIQUE (name),
    CONSTRAINT packaging_types_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.packaging_types IS 'Справочник "Тип упаковки/тара"';
COMMENT ON COLUMN dict.packaging_types.id IS 'ID типа упаковки';
COMMENT ON COLUMN dict.packaging_types.code IS 'Код-сокращение';
COMMENT ON COLUMN dict.packaging_types."name" IS 'Наименование';
COMMENT ON COLUMN dict.packaging_types.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.packaging_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.packaging_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.product_aggregate_states (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT aggregate_state_code_key UNIQUE (code),
    CONSTRAINT aggregate_state_name_key UNIQUE (name),
    CONSTRAINT aggregate_state_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.product_aggregate_states IS 'Справочник "Агрегатные состояния"';
COMMENT ON COLUMN dict.product_aggregate_states.id IS 'ID агрегатного состояния';
COMMENT ON COLUMN dict.product_aggregate_states.code IS 'Код-сокращение';
COMMENT ON COLUMN dict.product_aggregate_states."name" IS 'Наименование';
COMMENT ON COLUMN dict.product_aggregate_states.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.product_aggregate_states.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.product_aggregate_states.deleted_at IS 'Время удаления';

CREATE TABLE dict.product_grades (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT product_grades_name_key UNIQUE (name),
    CONSTRAINT product_grades_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.product_grades IS 'Справочник "Сорта продукции"';
COMMENT ON COLUMN dict.product_grades.id IS 'ID сорта продукции';
COMMENT ON COLUMN dict.product_grades."name" IS 'Наименование';
COMMENT ON COLUMN dict.product_grades.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.product_grades.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.product_grades.deleted_at IS 'Время удаления';

CREATE TABLE dict.product_groups (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code varchar(12) NOT NULL,
    "name" text NOT NULL,
    parent_id uuid NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    tariff_nomenclature varchar(6) NULL,
    is_hazardous bool NULL,
    CONSTRAINT product_groups_code_key UNIQUE (code),
    CONSTRAINT product_groups_pkey PRIMARY KEY (id),
    CONSTRAINT product_groups_parent_product_group_id_fkey FOREIGN KEY (parent_id) REFERENCES dict.product_groups(id)
);
COMMENT ON TABLE dict.product_groups IS 'Справочник "Группы номенклатуры"';
COMMENT ON COLUMN dict.product_groups.id IS 'ID группы номенклатуры';
COMMENT ON COLUMN dict.product_groups.code IS 'Код';
COMMENT ON COLUMN dict.product_groups."name" IS 'Наименование';
COMMENT ON COLUMN dict.product_groups.parent_id IS 'ID группы номенклатуры уровнем выше';
COMMENT ON COLUMN dict.product_groups.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.product_groups.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.product_groups.deleted_at IS 'Время удаления';
COMMENT ON COLUMN dict.product_groups.tariff_nomenclature IS 'Единая тарифно-статистическая номенклатура грузов';
COMMENT ON COLUMN dict.product_groups.is_hazardous IS 'Признак опасного груза';

CREATE TABLE dict.product_marks (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT product_marks_fullname_key UNIQUE (fullname),
    CONSTRAINT product_marks_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.product_marks IS 'Справочник "Марки продукции"';
COMMENT ON COLUMN dict.product_marks.id IS 'ID марки продукции';
COMMENT ON COLUMN dict.product_marks.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.product_marks.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.product_marks.created_at IS 'Дата добавления';
COMMENT ON COLUMN dict.product_marks.updated_at IS 'Дата редактирования';
COMMENT ON COLUMN dict.product_marks.deleted_at IS 'Дата удаления';

CREATE TABLE dict.product_naming_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT classes_pkey PRIMARY KEY (id),
    CONSTRAINT classes_uk UNIQUE (name)
);
COMMENT ON TABLE dict.product_naming_types IS 'Справочник "Виды продукции - типовые наименвоания"';
COMMENT ON COLUMN dict.product_naming_types.id IS 'ID вида продукции';
COMMENT ON COLUMN dict.product_naming_types."name" IS 'Наименование';
COMMENT ON COLUMN dict.product_naming_types.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.product_naming_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.product_naming_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.product_normative_docs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT normative_docs_name_key UNIQUE (name),
    CONSTRAINT normative_docs_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.product_normative_docs IS 'Справочник "Нормативные документы"';
COMMENT ON COLUMN dict.product_normative_docs.id IS 'ID нормативного документа';
COMMENT ON COLUMN dict.product_normative_docs."name" IS 'Наименование';
COMMENT ON COLUMN dict.product_normative_docs.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.product_normative_docs.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.product_normative_docs.deleted_at IS 'Время удаления';

CREATE TABLE dict.product_quality (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT qualities_code_key UNIQUE (shortname),
    CONSTRAINT qualities_name_key UNIQUE (fullname),
    CONSTRAINT qualities_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.product_quality IS 'Справочник "Качество продукции"';
COMMENT ON COLUMN dict.product_quality.id IS 'ID качества продукции';
COMMENT ON COLUMN dict.product_quality.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.product_quality.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.product_quality.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.product_quality.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.product_quality.deleted_at IS 'Время удаления';

CREATE TABLE dict.product_sizes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT sizes_name_key UNIQUE (name),
    CONSTRAINT sizes_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.product_sizes IS 'Справочник "Размерные характеристики"';
COMMENT ON COLUMN dict.product_sizes.id IS 'ID размерной характеристики';
COMMENT ON COLUMN dict.product_sizes."name" IS 'Наименование';
COMMENT ON COLUMN dict.product_sizes.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.product_sizes.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.product_sizes.deleted_at IS 'Время удаления';

CREATE TABLE dict.routepoint_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT routepoint_types_name_uk UNIQUE (name),
    CONSTRAINT routepoint_types_pk PRIMARY KEY (id)
);
COMMENT ON TABLE dict.routepoint_types IS 'Справочник "Типы пунктов отправки/доставки"';
COMMENT ON COLUMN dict.routepoint_types.id IS 'ID типа пункта отправки/доставки';
COMMENT ON COLUMN dict.routepoint_types."name" IS 'Наименование';
COMMENT ON COLUMN dict.routepoint_types.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.routepoint_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.routepoint_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.transport_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT delivery_code_key UNIQUE (code),
    CONSTRAINT delivery_fullname_key UNIQUE (fullname),
    CONSTRAINT delivery_pkey PRIMARY KEY (id),
    CONSTRAINT delivery_shortname_key UNIQUE (shortname)
);
COMMENT ON TABLE dict.transport_types IS 'Справочник "Транспорт"';
COMMENT ON COLUMN dict.transport_types.id IS 'ID';
COMMENT ON COLUMN dict.transport_types.code IS 'Код';
COMMENT ON COLUMN dict.transport_types.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.transport_types.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.transport_types.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.transport_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.transport_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.uom (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code varchar(3) NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    parent_id uuid NULL,
    conv_coeff numeric(10, 9) NULL,
    CONSTRAINT uom_code_key UNIQUE (code),
    CONSTRAINT uom_fullname_key UNIQUE (fullname),
    CONSTRAINT uom_pkey PRIMARY KEY (id),
    CONSTRAINT uom_shortname_key UNIQUE (shortname),
    CONSTRAINT uom_uom_fk FOREIGN KEY (parent_id) REFERENCES dict.uom(id)
);
COMMENT ON TABLE dict.uom IS 'Справочник "Единицы измерения"';
COMMENT ON COLUMN dict.uom.id IS 'ID единицы измерения';
COMMENT ON COLUMN dict.uom.code IS 'Код ОКЕИ';
COMMENT ON COLUMN dict.uom.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.uom.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.uom.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.uom.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.uom.deleted_at IS 'Время удаления';
COMMENT ON COLUMN dict.uom.parent_id IS 'ID родительской ЕИ';
COMMENT ON COLUMN dict.uom.conv_coeff IS 'Коэффициент перевода в родительскую ЕИ';

CREATE TABLE dict.vehicle_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT vehicle_types_name_key UNIQUE (name),
    CONSTRAINT vehicle_types_pkey PRIMARY KEY (id)
);
COMMENT ON TABLE dict.vehicle_types IS 'Справочник "Типы подвижного состава"';
COMMENT ON COLUMN dict.vehicle_types.id IS 'ID';
COMMENT ON COLUMN dict.vehicle_types."name" IS 'Наименование';
COMMENT ON COLUMN dict.vehicle_types.created_at IS 'Время создания';
COMMENT ON COLUMN dict.vehicle_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.vehicle_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.orgs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    inn text NULL,
    prefix_en text NOT NULL,
    prefix_ru text NOT NULL,
    directum_rx_code text NULL,
    entry_date date NULL,
    exit_date date NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    org_type_id uuid NULL,
    org_branch_id uuid NULL,
    CONSTRAINT orgs_directum_rx_code_key UNIQUE (directum_rx_code),
    CONSTRAINT orgs_fullname_key UNIQUE (fullname),
    CONSTRAINT orgs_inn_key UNIQUE (inn),
    CONSTRAINT orgs_pkey PRIMARY KEY (id),
    CONSTRAINT orgs_prefix_en_key UNIQUE (prefix_en),
    CONSTRAINT orgs_prefix_ru_key UNIQUE (prefix_ru),
    CONSTRAINT orgs_shortname_key UNIQUE (shortname),
    CONSTRAINT orgs_org_branches_fk FOREIGN KEY (org_branch_id) REFERENCES dict.org_branches(id),
    CONSTRAINT orgs_org_types_fk FOREIGN KEY (org_type_id) REFERENCES dict.org_types(id)
);
COMMENT ON TABLE dict.orgs IS 'Справочник "Организации"';
COMMENT ON COLUMN dict.orgs.id IS 'ID организации';
COMMENT ON COLUMN dict.orgs.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.orgs.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.orgs.inn IS 'ИНН';
COMMENT ON COLUMN dict.orgs.prefix_en IS 'Английский префикс/код';
COMMENT ON COLUMN dict.orgs.prefix_ru IS 'Русский префикс/код';
COMMENT ON COLUMN dict.orgs.directum_rx_code IS 'Код Directum RX';
COMMENT ON COLUMN dict.orgs.entry_date IS 'Дата вхождения в периметр';
COMMENT ON COLUMN dict.orgs.exit_date IS 'Дата выхода из периметра';
COMMENT ON COLUMN dict.orgs.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.orgs.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.orgs.deleted_at IS 'Время удаления';
COMMENT ON COLUMN dict.orgs.org_type_id IS 'ID типа организации';
COMMENT ON COLUMN dict.orgs.org_branch_id IS 'ID ветки организации';

CREATE TABLE dict.packaging (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code text NOT NULL,
    "name" text NOT NULL,
    packaging_type_id uuid NULL,
    count numeric(12, 6) NULL,
    uom_id uuid NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT packaging_name_key UNIQUE (name),
    CONSTRAINT packaging_pkey PRIMARY KEY (id),
    CONSTRAINT packaging_packaging_type_id_fkey FOREIGN KEY (packaging_type_id) REFERENCES dict.packaging_types(id),
    CONSTRAINT packaging_uom_id_fkey FOREIGN KEY (uom_id) REFERENCES dict.uom(id)
);
COMMENT ON TABLE dict.packaging IS 'Справочник "Упаковки/тара"';
COMMENT ON COLUMN dict.packaging.id IS 'ID упаковки';
COMMENT ON COLUMN dict.packaging.code IS 'Код';
COMMENT ON COLUMN dict.packaging."name" IS 'Наименование';
COMMENT ON COLUMN dict.packaging.packaging_type_id IS 'ID типа упаковки';
COMMENT ON COLUMN dict.packaging.count IS 'Количество продукта в упаковке';
COMMENT ON COLUMN dict.packaging.uom_id IS 'ID единицы измерения порции в упаковке';
COMMENT ON COLUMN dict.packaging.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.packaging.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.packaging.deleted_at IS 'Время удаления';

CREATE TABLE dict.regions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code varchar(3) NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    district_id uuid NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT regions_code_unique UNIQUE (code),
    CONSTRAINT regions_fullname_unique UNIQUE (fullname),
    CONSTRAINT regions_pk PRIMARY KEY (id),
    CONSTRAINT regions_shortname_unique UNIQUE (shortname),
    CONSTRAINT regions_district_id_fkey FOREIGN KEY (district_id) REFERENCES dict.districts(id)
);
COMMENT ON TABLE dict.regions IS 'Справочник "Административно-территориальные единицы РФ"';
COMMENT ON COLUMN dict.regions.id IS 'ID административно-территориальной единицы';
COMMENT ON COLUMN dict.regions.code IS 'Код';
COMMENT ON COLUMN dict.regions.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.regions.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.regions.district_id IS 'ID федерального округа';
COMMENT ON COLUMN dict.regions.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.regions.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.regions.deleted_at IS 'Время удаления';

CREATE TABLE dict.transport_types_vehicle_types (
    transport_type_id uuid NOT NULL,
    vehicle_type_id uuid NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT transport_types_vehicle_types_key UNIQUE (transport_type_id, vehicle_type_id),
    CONSTRAINT transport_types_vehicle_types_pk PRIMARY KEY (transport_type_id, vehicle_type_id),
    CONSTRAINT transport_types_vehicle_types_transport_type_id_fkey FOREIGN KEY (transport_type_id) REFERENCES dict.transport_types(id),
    CONSTRAINT transport_types_vehicle_types_vehicle_type_id_fkey FOREIGN KEY (vehicle_type_id) REFERENCES dict.vehicle_types(id)
);
COMMENT ON TABLE dict.transport_types_vehicle_types IS 'Таблица соответствия справочников "Транспорт" и "Типы подвижного состава"';
COMMENT ON COLUMN dict.transport_types_vehicle_types.transport_type_id IS 'ID типа транспорта';
COMMENT ON COLUMN dict.transport_types_vehicle_types.vehicle_type_id IS 'ID типа подвижного состава';
COMMENT ON COLUMN dict.transport_types_vehicle_types.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.transport_types_vehicle_types.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.transport_types_vehicle_types.deleted_at IS 'Время удаления';

CREATE TABLE dict.counterparts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    shortname text NULL,
    fullname text NULL,
    inn text NULL,
    ogrn text NULL,
    kpp text NULL,
    kpp_largest text NULL,
    org_id uuid NULL,
    counterpart_status_id uuid NULL,
    is_main bool NULL,
    is_legal bool NULL,
    holding_id uuid NULL,
    client_type_id uuid NULL,
    country_id uuid NULL,
    region_id uuid NULL,
    city text NULL,
    city_district text NULL,
    settlement text NULL,
    address text NULL,
    postal_code text NULL,
    timezone text NULL,
    lat text NULL,
    lon text NULL,
    opf_code text NULL,
    okpo_code text NULL,
    okato_code text NULL,
    oktmo_code text NULL,
    okfs_code text NULL,
    dadata_id text NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT counterparts_pkey PRIMARY KEY (id),
    CONSTRAINT counterparts_client_types_fk FOREIGN KEY (client_type_id) REFERENCES dict.client_types(id),
    CONSTRAINT counterparts_counterpart_statuses_fk FOREIGN KEY (counterpart_status_id) REFERENCES dict.counterpart_statuses(id),
    CONSTRAINT counterparts_countries_fk FOREIGN KEY (country_id) REFERENCES dict.countries(id),
    CONSTRAINT counterparts_holdings_fk FOREIGN KEY (holding_id) REFERENCES dict.holdings(id),
    CONSTRAINT counterparts_orgs_fk FOREIGN KEY (org_id) REFERENCES dict.orgs(id),
    CONSTRAINT counterparts_regions_fk FOREIGN KEY (region_id) REFERENCES dict.regions(id)
);
COMMENT ON COLUMN dict.counterparts.id IS 'ID контрагента';
COMMENT ON COLUMN dict.counterparts.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.counterparts.fullname IS 'Полное наименование';
COMMENT ON COLUMN dict.counterparts.inn IS 'ИНН';
COMMENT ON COLUMN dict.counterparts.ogrn IS 'ОГРН';
COMMENT ON COLUMN dict.counterparts.kpp IS 'КПП';
COMMENT ON COLUMN dict.counterparts.kpp_largest IS 'Наибольший КПП';
COMMENT ON COLUMN dict.counterparts.org_id IS 'ID организации';
COMMENT ON COLUMN dict.counterparts.counterpart_status_id IS 'ID статуса контрагента';
COMMENT ON COLUMN dict.counterparts.is_main IS 'Головная ли организация (если нет, то филиал)';
COMMENT ON COLUMN dict.counterparts.is_legal IS 'Организация ли (если нет, то ИП)';
COMMENT ON COLUMN dict.counterparts.holding_id IS 'ID холдинга';
COMMENT ON COLUMN dict.counterparts.client_type_id IS 'ID типа клиента';
COMMENT ON COLUMN dict.counterparts.country_id IS 'ID страны';
COMMENT ON COLUMN dict.counterparts.region_id IS 'ID региона РФ (если страна РФ)';
COMMENT ON COLUMN dict.counterparts.city IS 'Город';
COMMENT ON COLUMN dict.counterparts.city_district IS 'Район города';
COMMENT ON COLUMN dict.counterparts.settlement IS 'Населённый пункт';
COMMENT ON COLUMN dict.counterparts.address IS 'Юридический адрес';
COMMENT ON COLUMN dict.counterparts.postal_code IS 'Почтовый индекс';
COMMENT ON COLUMN dict.counterparts.timezone IS 'Часовой пояс';
COMMENT ON COLUMN dict.counterparts.lat IS 'Широта (надо сменить тип)';
COMMENT ON COLUMN dict.counterparts.lon IS 'Долгота (надо сменить тип)';
COMMENT ON COLUMN dict.counterparts.opf_code IS 'Код ОПФ/ОКОПФ';
COMMENT ON COLUMN dict.counterparts.okpo_code IS 'Код ОКПО';
COMMENT ON COLUMN dict.counterparts.okato_code IS 'Код ОКАТО';
COMMENT ON COLUMN dict.counterparts.oktmo_code IS 'Код ОКТМО';
COMMENT ON COLUMN dict.counterparts.okfs_code IS 'Код ОКФС';
COMMENT ON COLUMN dict.counterparts.dadata_id IS 'ID контрагента в DaData (если пуст, значит КА взят не из DaData)';
COMMENT ON COLUMN dict.counterparts.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.counterparts.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.counterparts.deleted_at IS 'Время удаления';

CREATE TABLE dict.products (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    code varchar(7) NOT NULL,
    shortname text NOT NULL,
    fullname text NOT NULL,
    fullname_out_pack text NULL,
    uom_id uuid NULL,
    product_group_id uuid NULL,
    packaging_id uuid NULL,
    product_aggregate_state_id uuid NULL,
    product_mark_id uuid NULL,
    product_grade_id uuid NULL,
    product_size_id uuid NULL,
    product_normative_doc_id uuid NULL,
    product_naming_type_id uuid NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    CONSTRAINT products_code_key UNIQUE (code),
    CONSTRAINT products_pkey PRIMARY KEY (id),
    CONSTRAINT products_aggregate_state_id_fkey FOREIGN KEY (product_aggregate_state_id) REFERENCES dict.product_aggregate_states(id),
    CONSTRAINT products_grade_id_fkey FOREIGN KEY (product_grade_id) REFERENCES dict.product_grades(id),
    CONSTRAINT products_naming_type_id_fkey FOREIGN KEY (product_naming_type_id) REFERENCES dict.product_naming_types(id),
    CONSTRAINT products_normative_doc_id_fkey FOREIGN KEY (product_normative_doc_id) REFERENCES dict.product_normative_docs(id),
    CONSTRAINT products_packaging_id_fkey FOREIGN KEY (packaging_id) REFERENCES dict.packaging(id),
    CONSTRAINT products_product_group_id_fkey FOREIGN KEY (product_group_id) REFERENCES dict.product_groups(id),
    CONSTRAINT products_product_mark_id_fkey FOREIGN KEY (product_mark_id) REFERENCES dict.product_marks(id),
    CONSTRAINT products_size_id_fkey FOREIGN KEY (product_size_id) REFERENCES dict.product_sizes(id),
    CONSTRAINT products_uom_id_fkey FOREIGN KEY (uom_id) REFERENCES dict.uom(id)
);
COMMENT ON TABLE dict.products IS 'Справочник "Продукты"';
COMMENT ON COLUMN dict.products.id IS 'ID продукта';
COMMENT ON COLUMN dict.products.code IS 'Код';
COMMENT ON COLUMN dict.products.shortname IS 'Краткое наименование';
COMMENT ON COLUMN dict.products.fullname IS 'Полное наименование со всеми характеристиками и фасовкой';
COMMENT ON COLUMN dict.products.fullname_out_pack IS 'Полное наименование БЕЗ фасовки';
COMMENT ON COLUMN dict.products.uom_id IS 'ID единицы измерения';
COMMENT ON COLUMN dict.products.product_group_id IS 'ID группы номенклатуры';
COMMENT ON COLUMN dict.products.packaging_id IS 'ID упаковки/тары';
COMMENT ON COLUMN dict.products.product_aggregate_state_id IS 'ID агрегатного состояния';
COMMENT ON COLUMN dict.products.product_mark_id IS 'ID марки продукта';
COMMENT ON COLUMN dict.products.product_grade_id IS 'ID сорта продукции';
COMMENT ON COLUMN dict.products.product_size_id IS 'ID размерной характеристики';
COMMENT ON COLUMN dict.products.product_normative_doc_id IS 'ID нормативного документа';
COMMENT ON COLUMN dict.products.product_naming_type_id IS 'ID вида продукции';
COMMENT ON COLUMN dict.products.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.products.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.products.deleted_at IS 'Время удаления';

CREATE TABLE dict.routepoints (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    "name" text NOT NULL,
    routepoint_type_id uuid NOT NULL,
    country_id uuid NULL,
    region_id uuid NULL,
    settlement text NULL,
    station text NULL,
    port text NULL,
    sez text NULL,
    created_at timestamptz DEFAULT now() NOT NULL,
    updated_at timestamptz DEFAULT now() NOT NULL,
    deleted_at timestamptz NULL,
    address text NULL,
    fias_code text NULL,
    kladr_code text NULL,
    lat text NULL,
    lon text NULL,
    code text NULL,
    city text NULL,
    city_district text NULL,
    street text NULL,
    building text NULL,
    CONSTRAINT kppk_routepoints_name_uk UNIQUE (name),
    CONSTRAINT kppk_routepoints_pk PRIMARY KEY (id),
    CONSTRAINT routepoints_address_uk UNIQUE (address),
    CONSTRAINT routepoints_code_uk UNIQUE (code),
    CONSTRAINT routepoints_fias_code_uk UNIQUE (fias_code),
    CONSTRAINT routepoints_fias_uk UNIQUE (fias_code),
    CONSTRAINT routepoints_kladr_code_uk UNIQUE (kladr_code),
    CONSTRAINT routepoints_kladr_uk UNIQUE (kladr_code),
    CONSTRAINT kppk_routepoints_countries_fk FOREIGN KEY (country_id) REFERENCES dict.countries(id),
    CONSTRAINT kppk_routepoints_regions_fk FOREIGN KEY (region_id) REFERENCES dict.regions(id),
    CONSTRAINT kppk_routepoints_routepoint_types_fk FOREIGN KEY (routepoint_type_id) REFERENCES dict.routepoint_types(id)
);
COMMENT ON TABLE dict.routepoints IS 'Справочник "Пункты отправки/доставки"';
COMMENT ON COLUMN dict.routepoints.id IS 'ID пункта отправки/доставки';
COMMENT ON COLUMN dict.routepoints."name" IS 'Наименование';
COMMENT ON COLUMN dict.routepoints.routepoint_type_id IS 'ID типа пункта отправки/доставки';
COMMENT ON COLUMN dict.routepoints.country_id IS 'ID страны';
COMMENT ON COLUMN dict.routepoints.region_id IS 'ID региона';
COMMENT ON COLUMN dict.routepoints.settlement IS 'Населённый пункт';
COMMENT ON COLUMN dict.routepoints.station IS 'Ж/Д станция';
COMMENT ON COLUMN dict.routepoints.port IS 'Порт';
COMMENT ON COLUMN dict.routepoints.sez IS 'Особая экономическая зона';
COMMENT ON COLUMN dict.routepoints.created_at IS 'Время добавления';
COMMENT ON COLUMN dict.routepoints.updated_at IS 'Время редактирования';
COMMENT ON COLUMN dict.routepoints.deleted_at IS 'Время удаления';
COMMENT ON COLUMN dict.routepoints.address IS 'Адрес';
COMMENT ON COLUMN dict.routepoints.fias_code IS 'Код ФИАС';
COMMENT ON COLUMN dict.routepoints.kladr_code IS 'Код КЛАДР';
COMMENT ON COLUMN dict.routepoints.lat IS 'Широта';
COMMENT ON COLUMN dict.routepoints.lon IS 'Долгота';
COMMENT ON COLUMN dict.routepoints.code IS 'Код';
COMMENT ON COLUMN dict.routepoints.city IS 'Город';
COMMENT ON COLUMN dict.routepoints.city_district IS 'Район города';
COMMENT ON COLUMN dict.routepoints.street IS 'Улица';
COMMENT ON COLUMN dict.routepoints.building IS 'Здание/дом';
