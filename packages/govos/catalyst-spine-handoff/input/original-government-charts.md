I’d restructure it as a **multi-resolution map** rather than one giant graph. The top-level diagram becomes the navigation/index, and each branch gets its own detailed view. We keep stable conceptual IDs across the diagrams so the same entity means the same thing everywhere.

One correction from the source image is worth preserving explicitly: CDC/FDA/NIH belong under HHS, not Congress. I’ve retained their appearance in the legislative view as **cross-references**, not reporting relationships.

## 0. Federal government — system map

```mermaid
flowchart TB

    US["🇺🇸 U.S. Federal Government"]

    Constitution["U.S. Constitution"]

    LEG["Legislative Branch<br/>Article I"]
    EXEC["Executive Branch<br/>Article II"]
    JUD["Judicial Branch<br/>Article III"]

    IND["Independent &<br/>Semi-Independent Agencies"]
    GSE["Government-Owned /<br/>Sponsored Enterprises"]

    Constitution --> US

    US --> LEG
    US --> EXEC
    US --> JUD

    US -. delegated / statutory authority .-> IND
    US -. charter / ownership / sponsorship .-> GSE

    LEG <-->|legislation / oversight| EXEC
    EXEC <-->|appointments / enforcement| JUD
    LEG <-->|statutes / jurisdiction / confirmation| JUD

    LEG --> LEG_DETAIL["→ Legislative Detail"]
    EXEC --> EXEC_DETAIL["→ Executive Detail"]
    JUD --> JUD_DETAIL["→ Judicial Detail"]
    IND --> IND_DETAIL["→ Independent Agencies Detail"]
    GSE --> GSE_DETAIL["→ Government Enterprise Detail"]

    classDef root fill:#ece7ff,stroke:#554578,stroke-width:2px;
    classDef legislative fill:#e9f7fb,stroke:#24768b;
    classDef executive fill:#fff0f0,stroke:#b22b2b;
    classDef judicial fill:#fffbea,stroke:#b49a19;
    classDef external fill:#f3f4f5,stroke:#777;

    class US,Constitution root;
    class LEG,LEG_DETAIL legislative;
    class EXEC,EXEC_DETAIL executive;
    class JUD,JUD_DETAIL judicial;
    class IND,IND_DETAIL,GSE,GSE_DETAIL external;
```

---

# 1. Legislative branch

This view keeps Congress relatively clean while showing its support institutions and the cross-branch relationships that matter.

```mermaid
flowchart TB

    LEG["Legislative Branch<br/>Article I"]

    CONGRESS["Congress"]

    HOUSE["House of Representatives"]
    SENATE["Senate"]

    LEG --> CONGRESS
    CONGRESS --> HOUSE
    CONGRESS --> SENATE

    %% =====================================================
    %% HOUSE / SENATE CONSTITUTIONAL FUNCTIONS
    %% =====================================================

    HOUSE --> HOUSE_LEG["Legislation"]
    HOUSE --> HOUSE_BUDGET["Revenue / Appropriations"]
    HOUSE --> HOUSE_IMPEACH["Impeachment"]

    SENATE --> SENATE_LEG["Legislation"]
    SENATE --> SENATE_CONFIRM["Advice & Consent"]
    SENATE --> SENATE_TREATY["Treaties"]
    SENATE --> SENATE_TRIAL["Impeachment Trials"]

    %% =====================================================
    %% LEGISLATIVE SUPPORT
    %% =====================================================

    subgraph LEGIS_AGENCIES["Legislative Support Agencies"]
        direction TB

        CBO["CBO<br/>Congressional Budget Office"]
        GAO["GAO<br/>Government Accountability Office"]
        GPO["GPO<br/>Government Publishing Office"]
        LOC["LOC<br/>Library of Congress"]
        BOT["U.S. Botanic Garden"]
        AOC["Architect of the Capitol"]
    end

    CONGRESS --> LEGIS_AGENCIES

    %% =====================================================
    %% CROSS-BRANCH CONNECTIONS
    %% =====================================================

    EXEC["Executive Branch"]
    POTUS["President"]
    CABINET["Cabinet / Executive Departments"]

    JUD["Judicial Branch"]
    SCOTUS["Supreme Court"]

    CONGRESS -->|passes legislation| POTUS
    POTUS -->|signs / vetoes| CONGRESS

    SENATE -->|confirms senior appointments| CABINET
    SENATE -->|confirms federal judges| SCOTUS

    HOUSE -->|oversight| EXEC
    SENATE -->|oversight| EXEC

    CONGRESS -->|creates lower federal courts| JUD
    CONGRESS -->|sets statutory jurisdiction| JUD

    %% =====================================================
    %% SOURCE-CHART CROSS REFERENCES
    %% =====================================================

    subgraph HEALTH_XREF["Health Agencies — Cross Reference"]
        CDC["CDC"]
        FDA["FDA"]
        NIH["NIH"]
    end

    HOUSE -. source chart referenced .-> HEALTH_XREF

    HHS["HHS<br/>Actual Executive Parent"]
    HHS --> CDC
    HHS --> FDA
    HHS --> NIH

    classDef legislative fill:#e9f7fb,stroke:#24768b;
    classDef executive fill:#fff0f0,stroke:#b22b2b;
    classDef judicial fill:#fffbea,stroke:#b49a19;
    classDef note fill:#f7f7f7,stroke:#999,stroke-dasharray:5 5;

    class LEG,CONGRESS,HOUSE,SENATE,HOUSE_LEG,HOUSE_BUDGET,HOUSE_IMPEACH,SENATE_LEG,SENATE_CONFIRM,SENATE_TREATY,SENATE_TRIAL,CBO,GAO,GPO,LOC,BOT,AOC legislative;
    class EXEC,POTUS,CABINET,HHS executive;
    class JUD,SCOTUS judicial;
    class HEALTH_XREF,CDC,FDA,NIH note;
```

---

# 2. Executive branch — high-level control plane

I’d split the executive branch into **two views**, because otherwise it becomes unreadable.

The first shows the President, Cabinet, DOJ, DOD and Executive Office.

```mermaid
flowchart TB

    EXEC["Executive Branch<br/>Article II"]

    POTUS["POTUS<br/>President of the United States"]
    VP["Vice President"]

    EXEC --> POTUS
    POTUS --> VP

    %% =====================================================
    %% PRESIDENTIAL STRUCTURE
    %% =====================================================

    CABINET["The Cabinet"]
    EOP["Executive Office<br/>of the President"]

    POTUS --> CABINET
    POTUS --> EOP

    %% =====================================================
    %% CABINET DEPARTMENTS
    %% =====================================================

    HHS["HHS<br/>Health & Human Services"]
    TREAS["Treasury"]
    DOE["DOE<br/>Energy"]
    STATE["State"]
    DOL["DOL<br/>Labor"]
    DHS["DHS<br/>Homeland Security"]

    DOC["DOC<br/>Commerce"]
    EDUCATION["Education"]
    VA["VA<br/>Veterans Affairs"]
    HUD["HUD<br/>Housing & Urban Development"]
    DOT["DOT<br/>Transportation"]
    USDA["USDA<br/>Agriculture"]
    DOI["DOI<br/>Interior"]

    DOD["DOD<br/>Defense"]
    DOJ["DOJ<br/>Justice"]

    CABINET --> HHS
    CABINET --> TREAS
    CABINET --> DOE
    CABINET --> STATE
    CABINET --> DOL
    CABINET --> DHS

    CABINET --> DOC
    CABINET --> EDUCATION
    CABINET --> VA
    CABINET --> HUD
    CABINET --> DOT
    CABINET --> USDA
    CABINET --> DOI

    CABINET --> DOD
    CABINET --> DOJ

    %% =====================================================
    %% EOP
    %% =====================================================

    WHO["White House Office"]
    OVP["Office of the Vice President"]
    NSC["National Security Council"]
    OOA["Office of Administration"]

    OMB["OMB<br/>Office of Management & Budget"]
    CEA["Council of Economic Advisers"]
    CEQ["Council on Environmental Quality"]

    ONDCP["Office of National Drug Control Policy"]
    OPE["Office of Policy Development"]
    OSTP["Office of Science & Technology Policy"]
    USTR["Office of the U.S. Trade Representative"]

    EOP --> WHO
    EOP --> OVP
    EOP --> NSC
    EOP --> OOA

    EOP --> OMB
    EOP --> CEA
    EOP --> CEQ

    EOP --> ONDCP
    EOP --> OPE
    EOP --> OSTP
    EOP --> USTR

    %% =====================================================
    %% CROSS BRANCH
    %% =====================================================

    CONGRESS["Congress"]
    JUD["Federal Judiciary"]

    CONGRESS -->|appropriations / statutes| EXEC
    EXEC -->|implements statutes| CONGRESS

    EXEC -->|nominates judges| JUD
    JUD -->|judicial review| EXEC

    classDef executive fill:#fff0f0,stroke:#b22b2b;
    classDef legislative fill:#e9f7fb,stroke:#24768b;
    classDef judicial fill:#fffbea,stroke:#b49a19;

    class EXEC,POTUS,VP,CABINET,EOP,HHS,TREAS,DOE,STATE,DOL,DHS,DOC,EDUCATION,VA,HUD,DOT,USDA,DOI,DOD,DOJ,WHO,OVP,NSC,OOA,OMB,CEA,CEQ,ONDCP,OPE,OSTP,USTR executive;
    class CONGRESS legislative;
    class JUD judicial;
```

---

# 3. Executive branch — departments and subordinate agencies

This is the operational view.

```mermaid
flowchart LR

    EXEC["Executive Branch"]

    %% =====================================================
    %% HHS
    %% =====================================================

    subgraph SG_HHS["HHS — Health & Human Services"]
        HHS["HHS"]
        CDC["CDC<br/>Centers for Disease Control"]
        FDA["FDA<br/>Food & Drug Administration"]
        NIH["NIH<br/>National Institutes of Health"]

        HHS --> CDC
        HHS --> FDA
        HHS --> NIH
    end

    %% =====================================================
    %% TREASURY
    %% =====================================================

    subgraph SG_TREAS["Department of the Treasury"]
        TREAS["Treasury"]
        IRS["IRS"]
        MINT["U.S. Mint"]

        TREAS --> IRS
        TREAS --> MINT
    end

    %% =====================================================
    %% LABOR
    %% =====================================================

    subgraph SG_DOL["Department of Labor"]
        DOL["DOL"]
        OSHA["OSHA"]
        BLS["BLS"]

        DOL --> OSHA
        DOL --> BLS
    end

    %% =====================================================
    %% HOMELAND SECURITY
    %% =====================================================

    subgraph SG_DHS["Department of Homeland Security"]
        DHS["DHS"]
        TSA["TSA"]
        SECRET["Secret Service"]
        ICE["ICE"]
        CBP["CBP"]
        FEMA["FEMA"]

        DHS --> TSA
        DHS --> SECRET
        DHS --> ICE
        DHS --> CBP
        DHS --> FEMA
    end

    %% =====================================================
    %% COMMERCE
    %% =====================================================

    subgraph SG_DOC["Department of Commerce"]
        DOC["DOC"]
        NWS["NWS<br/>National Weather Service"]
        USPTO["USPTO"]
        CENSUS["Census Bureau"]

        DOC --> NWS
        DOC --> USPTO
        DOC --> CENSUS
    end

    %% =====================================================
    %% TRANSPORTATION
    %% =====================================================

    subgraph SG_DOT["Department of Transportation"]
        DOT["DOT"]
        FAA["FAA"]

        DOT --> FAA
    end

    %% =====================================================
    %% AGRICULTURE
    %% =====================================================

    subgraph SG_USDA["Department of Agriculture"]
        USDA["USDA"]
        USFS["USFS<br/>U.S. Forest Service"]

        USDA --> USFS
    end

    %% =====================================================
    %% INTERIOR
    %% =====================================================

    subgraph SG_DOI["Department of the Interior"]
        DOI["DOI"]
        BLM["BLM"]
        NPS["NPS<br/>National Park Service"]

        DOI --> BLM
        DOI --> NPS
    end

    %% =====================================================
    %% JUSTICE
    %% =====================================================

    subgraph SG_DOJ["Department of Justice"]
        DOJ["DOJ"]
        AG["Attorney General"]

        FBI["FBI"]
        ATF["ATF"]
        DEA["DEA"]
        MARSHALS["U.S. Marshals"]
        OSC["Office of Special Counsel"]

        DOJ --> AG

        DOJ --> FBI
        DOJ --> ATF
        DOJ --> DEA
        DOJ --> MARSHALS
        DOJ --> OSC
    end

    %% =====================================================
    %% DEFENSE
    %% =====================================================

    subgraph SG_DOD["Department of Defense"]
        DOD["DOD"]

        ARMY["Army"]
        NAVY["Navy"]
        AF["Air Force"]
        MARINES["Marine Corps"]
        SPACE["Space Force"]

        DOD --> ARMY
        DOD --> NAVY
        DOD --> AF
        DOD --> MARINES
        DOD --> SPACE
    end

    %% =====================================================
    %% DEPARTMENTS WITHOUT SUBAGENCIES SHOWN IN SOURCE
    %% =====================================================

    DOE["DOE<br/>Energy"]
    STATE["State"]
    EDUCATION["Education"]
    VA["Veterans Affairs"]
    HUD["Housing & Urban Development"]

    EXEC --> HHS
    EXEC --> TREAS
    EXEC --> DOL
    EXEC --> DHS
    EXEC --> DOC
    EXEC --> DOT
    EXEC --> USDA
    EXEC --> DOI
    EXEC --> DOJ
    EXEC --> DOD

    EXEC --> DOE
    EXEC --> STATE
    EXEC --> EDUCATION
    EXEC --> VA
    EXEC --> HUD

    classDef executive fill:#fff0f0,stroke:#b22b2b;
    class EXEC,HHS,CDC,FDA,NIH,TREAS,IRS,MINT,DOL,OSHA,BLS,DHS,TSA,SECRET,ICE,CBP,FEMA,DOC,NWS,USPTO,CENSUS,DOT,FAA,USDA,USFS,DOI,BLM,NPS,DOJ,AG,FBI,ATF,DEA,MARSHALS,OSC,DOD,ARMY,NAVY,AF,MARINES,SPACE,DOE,STATE,EDUCATION,VA,HUD executive;
```

---

# 4. Judicial branch

I’d model this as both the **appeals hierarchy** and the administrative/specialized court ecosystem.

```mermaid
flowchart TB

    JUD["Judicial Branch<br/>Article III"]

    SCOTUS["Supreme Court<br/>of the United States"]

    CIRCUIT["U.S. Courts of Appeals"]
    DISTRICT["U.S. District Courts"]

    JUD --> SCOTUS
    SCOTUS --> CIRCUIT
    CIRCUIT --> DISTRICT

    %% =====================================================
    %% SPECIALIZED / OTHER COURTS
    %% =====================================================

    subgraph SPECIAL["Other Judicial Courts & Offices"]
        CLAIMS["Federal Claims Court"]
        TAX["U.S. Tax Court"]
        TERRITORIAL["Territorial Courts"]
        CIT["U.S. Court of International Trade"]

        APPEALS_AF["Court of Appeals<br/>for the Armed Forces"]
        VETERANS["Court of Appeals<br/>for Veterans Claims"]

        AO["Administrative Office<br/>of the U.S. Courts"]
        FJC["Federal Judicial Center"]
        SENTENCING["U.S. Sentencing Commission"]
    end

    JUD --> SPECIAL

    %% =====================================================
    %% CROSS-BRANCH RELATIONSHIPS
    %% =====================================================

    POTUS["President"]
    SENATE["Senate"]
    CONGRESS["Congress"]

    POTUS -->|nominates Article III judges| SCOTUS
    SENATE -->|advice & consent| SCOTUS

    CONGRESS -->|creates lower federal courts| CIRCUIT
    CONGRESS -->|creates lower federal courts| DISTRICT

    CONGRESS -->|statutory jurisdiction| SPECIAL

    SCOTUS -. judicial review .-> CONGRESS
    SCOTUS -. judicial review .-> POTUS

    classDef judicial fill:#fffbea,stroke:#b49a19;
    classDef executive fill:#fff0f0,stroke:#b22b2b;
    classDef legislative fill:#e9f7fb,stroke:#24768b;

    class JUD,SCOTUS,CIRCUIT,DISTRICT,CLAIMS,TAX,TERRITORIAL,CIT,APPEALS_AF,VETERANS,AO,FJC,SENTENCING judicial;
    class POTUS executive;
    class SENATE,CONGRESS legislative;
```

---

# 5. Independent and semi-independent agencies

This section gets its own graph because these entities don't fit neatly beneath the Cabinet hierarchy.

```mermaid
flowchart TB

    US["U.S. Federal Government"]

    IND["Independent & Semi-Independent Agencies"]

    US -. statutory / independent authority .-> IND

    %% =====================================================
    %% REGULATORY / GOVERNANCE
    %% =====================================================

    subgraph REG["Regulatory / Governance"]
        EPA["EPA"]
        EEOC["EEOC"]
        FCC["FCC"]
        FEC["FEC"]
        FTC["FTC"]
        NRC["NRC"]
        SEC["SEC"]
        CFTC["CFTC"]
        NCUA["NCUA"]
        PRC["Postal Regulatory Commission"]
        USCCR["U.S. Commission on Civil Rights"]
    end

    %% =====================================================
    %% FINANCE / ECONOMY
    %% =====================================================

    subgraph FIN["Finance / Economic System"]
        FED["Federal Reserve System"]
        FCA["Farm Credit Administration"]
        FHFA["Federal Housing Finance Agency"]
    end

    %% =====================================================
    %% SCIENCE / CULTURE
    %% =====================================================

    subgraph SCI["Science / Archives / Culture"]
        NASA["NASA"]
        NSF["NSF"]
        NARA["National Archives & Records Administration"]
        NEH["National Endowment for the Humanities"]
    end

    %% =====================================================
    %% WORKFORCE / LABOR
    %% =====================================================

    subgraph LABOR["Labor / Workforce"]
        NLRB["National Labor Relations Board"]
        FLRA["Federal Labor Relations Authority"]
        FMCS["Federal Mediation & Conciliation Service"]
        FMSHRC["Federal Mine Safety & Health Review Commission"]
        MSPB["Merit Systems Protection Board"]
        NMB["National Mediation Board"]
        OPM["Office of Personnel Management"]
        FRTIB["Federal Retirement Thrift Investment Board"]
    end

    %% =====================================================
    %% GOVERNMENT OPERATIONS
    %% =====================================================

    subgraph GOVOPS["Government Operations"]
        GSA["General Services Administration"]
        OGE["Office of Government Ethics"]
        SBA["Small Business Administration"]
        SSA["Social Security Administration"]
        USPS["U.S. Postal Service"]
    end

    %% =====================================================
    %% SECURITY / INTERNATIONAL
    %% =====================================================

    subgraph SECURITY["Security / International"]
        CIA["CIA"]
        PEACECORPS["Peace Corps"]
        ITC["International Trade Commission"]
    end

    %% =====================================================
    %% OTHER
    %% =====================================================

    subgraph OTHER["Other Independent Bodies"]
        DNFSB["Defense Nuclear Facilities Safety Board"]
        FMC["Federal Maritime Commission"]
    end

    IND --> REG
    IND --> FIN
    IND --> SCI
    IND --> LABOR
    IND --> GOVOPS
    IND --> SECURITY
    IND --> OTHER

    classDef independent fill:#fff1f1,stroke:#bb5555;
    class US,IND,REG,FIN,SCI,LABOR,GOVOPS,SECURITY,OTHER,EPA,EEOC,FCC,FEC,FTC,NRC,SEC,CFTC,NCUA,PRC,USCCR,FED,FCA,FHFA,NASA,NSF,NARA,NEH,NLRB,FLRA,FMCS,FMSHRC,MSPB,NMB,OPM,FRTIB,GSA,OGE,SBA,SSA,USPS,CIA,PEACECORPS,ITC,DNFSB,FMC independent;
```

---

# 6. Government-owned / government-sponsored entities

This one is materially different from the agency graph, so I would not mix them.

```mermaid
flowchart TB

    US["U.S. Federal Government"]

    GSE["Government-Owned /<br/>Sponsored Enterprises"]

    US -. charter / ownership / sponsorship .-> GSE

    %% =====================================================
    %% TRANSPORTATION / INFRASTRUCTURE
    %% =====================================================

    subgraph INFRA["Transportation / Infrastructure"]
        AMTRAK["Amtrak"]
        TVA["Tennessee Valley Authority"]
    end

    %% =====================================================
    %% MEDIA / CULTURE / CIVIC
    %% =====================================================

    subgraph CIVIC["Media / Culture / Civic"]
        CPB["Corporation for Public Broadcasting"]
        SMITHSONIAN["Smithsonian Institution"]
        CNCS["Corporation for National & Community Service"]
        LEGAL["Legal Services Corporation"]
    end

    %% =====================================================
    %% HOUSING / MORTGAGE FINANCE
    %% =====================================================

    subgraph HOUSING["Housing / Mortgage Finance"]
        FANNIE["Fannie Mae"]
        FREDDIE["Freddie Mac"]
        GINNIE["Ginnie Mae"]

        FHLB["Federal Home Loan Banks"]
        FHLM["Federal Home Loan Mortgage Corp."]
    end

    %% =====================================================
    %% AGRICULTURAL / FARM CREDIT
    %% =====================================================

    subgraph FARM["Agricultural / Farm Credit"]
        FAMC["Farm Credit System"]
        FARMER_MAC["Farmer Mac"]
        CCC["Commodity Credit Corporation"]
    end

    %% =====================================================
    %% FINANCIAL / DEVELOPMENT
    %% =====================================================

    subgraph FIN["Financial / Development"]
        FDIC["FDIC"]
        EXIM["Export-Import Bank of the U.S."]
        FFB["Federal Financing Bank"]
        ICO["Financing Corporation"]
        PENSION["Pension Benefit Guaranty Corporation"]
        DFC["U.S. International Development Finance Corporation"]
    end

    %% =====================================================
    %% OTHER
    %% =====================================================

    subgraph OTHER["Other"]
        UNICOR["Federal Prison Industries / UNICOR"]
    end

    GSE --> INFRA
    GSE --> CIVIC
    GSE --> HOUSING
    GSE --> FARM
    GSE --> FIN
    GSE --> OTHER

    classDef gse fill:#f3f4f5,stroke:#777;

    class US,GSE,INFRA,CIVIC,HOUSING,FARM,FIN,OTHER,AMTRAK,TVA,CPB,SMITHSONIAN,CNCS,LEGAL,FANNIE,FREDDIE,GINNIE,FHLB,FHLM,FAMC,FARMER_MAC,CCC,FDIC,EXIM,FFB,ICO,PENSION,DFC,UNICOR gse;
```

---

# 7. Cross-branch power / control-flow view

This is the view I think the original infographic is missing entirely. The org chart tells you **what exists**; this tells you **how authority moves**.

```mermaid
flowchart LR

    PEOPLE["The People"]

    HOUSE["House"]
    SENATE["Senate"]

    POTUS["President"]
    EXEC["Executive Departments & Agencies"]

    COURTS["Federal Courts"]
    SCOTUS["Supreme Court"]

    %% =====================================================
    %% ELECTION
    %% =====================================================

    PEOPLE -->|elect| HOUSE
    PEOPLE -->|elect| SENATE
    PEOPLE -->|elect through electoral system| POTUS

    %% =====================================================
    %% LEGISLATION
    %% =====================================================

    HOUSE -->|passes bill| SENATE
    SENATE -->|passes bill| POTUS

    POTUS -->|signs| LAW["Federal Law"]
    POTUS -->|vetoes| CONGRESS_OVERRIDE["Congressional Override"]

    CONGRESS_OVERRIDE -->|2/3 House + Senate| LAW

    %% =====================================================
    %% EXECUTION
    %% =====================================================

    LAW --> EXEC
    POTUS -->|executive authority| EXEC

    %% =====================================================
    %% JUDICIARY
    %% =====================================================

    EXEC -->|cases / enforcement actions| COURTS
    LAW -->|interpreted by| COURTS

    COURTS --> SCOTUS

    SCOTUS -. constitutional review .-> LAW
    SCOTUS -. review of executive action .-> EXEC

    %% =====================================================
    %% APPOINTMENTS
    %% =====================================================

    POTUS -->|nominates| NOMINEES["Judges & Senior Officials"]
    SENATE -->|confirms / rejects| NOMINEES

    NOMINEES --> COURTS
    NOMINEES --> EXEC

    %% =====================================================
    %% OVERSIGHT
    %% =====================================================

    HOUSE -. oversight .-> EXEC
    SENATE -. oversight .-> EXEC

    HOUSE -->|impeaches| IMPEACH["Impeachment"]
    IMPEACH --> SENATE
    SENATE -->|convicts / acquits| OFFICERS["Federal Officers"]

    classDef people fill:#ece7ff,stroke:#554578;
    classDef legislative fill:#e9f7fb,stroke:#24768b;
    classDef executive fill:#fff0f0,stroke:#b22b2b;
    classDef judicial fill:#fffbea,stroke:#b49a19;

    class PEOPLE people;
    class HOUSE,SENATE,CONGRESS_OVERRIDE,IMPEACH legislative;
    class POTUS,EXEC,NOMINEES,OFFICERS executive;
    class COURTS,SCOTUS judicial;
```

## Architecture I’d use in Obsidian

This gives you a fairly clean hierarchy:

```text
U.S. Federal Government
│
├── 00 - Federal Government Overview
│
├── 01 - Legislative Branch
│
├── 02 - Executive Branch
│   ├── Executive Control Plane
│   └── Departments and Agencies
│
├── 03 - Judicial Branch
│
├── 04 - Independent Agencies
│
├── 05 - Government Enterprises
│
└── 06 - Checks, Balances, and Authority Flow
```

The important architectural choice is that there are now **three different kinds of graph**, rather than pretending everything belongs in one tree:

- **Structural hierarchy** — “who sits under whom?”
- **Institutional grouping** — “what class of entity is this?”
- **Authority flow** — “who can do what to whom?”

That distinction makes the whole thing much more useful. A pure org chart badly represents the U.S. federal government because it isn't actually a single hierarchical organization; large parts of it are deliberately constructed as a network of competing authorities.