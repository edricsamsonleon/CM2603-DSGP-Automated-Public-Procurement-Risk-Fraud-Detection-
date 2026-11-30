window.CPV_CATEGORIES = [
  {
    cpv: "33000000-0",
    category: "Medical Equipment & Pharmaceuticals",
    docCount: 184,
    syntheticCount: 95,
    flaggedCount: 19,
    medianBaselineLkr: 42500000
  },
  {
    cpv: "45000000-7",
    category: "Civil Engineering & Road Construction",
    docCount: 162,
    syntheticCount: 80,
    flaggedCount: 24,
    medianBaselineLkr: 148000000
  },
  {
    cpv: "30000000-9",
    category: "IT Hardware, Servers & Office Machinery",
    docCount: 129,
    syntheticCount: 70,
    flaggedCount: 14,
    medianBaselineLkr: 18400000
  },
  {
    cpv: "09000000-3",
    category: "Petroleum, Fuel & Energy Supplies",
    docCount: 98,
    syntheticCount: 60,
    flaggedCount: 11,
    medianBaselineLkr: 89000000
  },
  {
    cpv: "34000000-7",
    category: "Transport Vehicles & Spare Parts",
    docCount: 61,
    syntheticCount: 65,
    flaggedCount: 7,
    medianBaselineLkr: 31200000
  },
  {
    cpv: "72000000-5",
    category: "Software Development & Cloud Services",
    docCount: 41,
    syntheticCount: 75,
    flaggedCount: 6,
    medianBaselineLkr: 14500000
  }
];

window.SEED_CONTRACTS = [
  {
    ocid: "ocds-lk-2026-MOH-0891",
    refNo: "DHS/P/WW/114/26",
    title: "Procurement of Surgical Consumables & Diagnostic Reagents",
    entity: "Ministry of Health (State Pharmaceuticals)",
    cpv: "33000000-0",
    cpvLabel: "Medical Equipment & Pharmaceuticals",
    supplier: "MedCore Lanka (Pvt) Ltd",
    awardAmountLkr: 94800000,
    cpiBaselineLkr: 51200000,
    bidWindowDays: 5,
    bidderCount: 1,
    riskScore: 0.91,
    riskLevel: "HIGH",
    cardinalFlags: [
      "SL-R01: Abbreviated Bidding Window (5 days < 14-day NPA threshold)",
      "SL-R02: Single-Bidder Competitive Tender Award",
      "SL-R04: +85.1% Deviation Above 20-Yr CPI Adjusted Retail Baseline"
    ],
    okfTriples: [
      "(Contract:DHS/P/WW/114/26) -[hasSupplier]-> (Entity:MedCore_Lanka)",
      "(Entity:MedCore_Lanka) -[wonConsecutiveTenders {count: 6}]-> (Entity:Ministry_of_Health)",
      "(Item:Diagnostic_Reagents) -[unitPriceVariance]-> (+85.1% vs CPI_2026_Baseline)",
      "(Tender:DHS/P/WW/114/26) -[violatesGuideline]-> (NPA_Manual_Sec_4.2_Min_Bid_Period)"
    ],
    ocdsJson: {
      ocid: "ocds-lk-2026-MOH-0891",
      tag: ["award"],
      tender: { id: "DHS/P/WW/114/26", mainProcurementCategory: "goods", numberOfTenderers: 1, tenderPeriod: { durationInDays: 5 } },
      awards: [{ value: { amount: 94800000, currency: "LKR" }, suppliers: [{ name: "MedCore Lanka (Pvt) Ltd" }] }]
    }
  },
  {
    ocid: "ocds-lk-2026-RDA-0412",
    refNo: "RDA/SP/NCB/2026/042",
    title: "Asphalt Concrete Overlay & Drainage Rehabilitation (A004)",
    entity: "Road Development Authority (RDA)",
    cpv: "45000000-7",
    cpvLabel: "Civil Engineering & Road Construction",
    supplier: "Kandy Civil & Highways Consortium",
    awardAmountLkr: 215000000,
    cpiBaselineLkr: 156000000,
    bidWindowDays: 14,
    bidderCount: 2,
    riskScore: 0.84,
    riskLevel: "HIGH",
    cardinalFlags: [
      "SL-R03: Split-Contract Threshold Clustering (3 awards < LKR 250M cap)",
      "SL-R04: +37.8% Bitumen Rate Markup Over CIDA Index"
    ],
    okfTriples: [
      "(Contract:RDA/SP/NCB/2026/042) -[clusteredWith]-> (Contracts:RDA_039, RDA_040)",
      "(Supplier:Kandy_Civil_Consortium) -[sharesDirectorAddressWith]-> (Bidder:Lanka_Pave_Holdings)",
      "(Tender:RDA/SP/NCB/2026/042) -[triggersAnomaly]-> (IsolationForest_CPV_45000000)"
    ],
    ocdsJson: {
      ocid: "ocds-lk-2026-RDA-0412",
      tag: ["award"],
      tender: { id: "RDA/SP/NCB/2026/042", mainProcurementCategory: "works", numberOfTenderers: 2, tenderPeriod: { durationInDays: 14 } },
      awards: [{ value: { amount: 215000000, currency: "LKR" }, suppliers: [{ name: "Kandy Civil & Highways Consortium" }] }]
    }
  },
  {
    ocid: "ocds-lk-2026-MOE-0178",
    refNo: "MOE/IT/SHP/2026/19",
    title: "Supply of 450 Smart Classroom Interactive Displays & UPS Units",
    entity: "Ministry of Education",
    cpv: "30000000-9",
    cpvLabel: "IT Hardware, Servers & Office Machinery",
    supplier: "Apex Digital Solutions (Pvt) Ltd",
    awardAmountLkr: 68500000,
    cpiBaselineLkr: 54000000,
    bidWindowDays: 10,
    bidderCount: 3,
    riskScore: 0.63,
    riskLevel: "MEDIUM",
    cardinalFlags: [
      "SL-R01: Sub-optimal Bidding Window (10 days for National Shopping)",
      "SL-R05: Brand-Locked Technical Specification Detected in PDF Schedule"
    ],
    okfTriples: [
      "(Tender:MOE/IT/SHP/2026/19) -[containsSpecConstraint]-> (Clause:Proprietary_Display_Model_X9)",
      "(Contract:MOE/IT/SHP/2026/19) -[anomalyScore]-> (0.63_Medium_Tier)"
    ],
    ocdsJson: {
      ocid: "ocds-lk-2026-MOE-0178",
      tag: ["award"],
      tender: { id: "MOE/IT/SHP/2026/19", mainProcurementCategory: "goods", numberOfTenderers: 3, tenderPeriod: { durationInDays: 10 } },
      awards: [{ value: { amount: 68500000, currency: "LKR" }, suppliers: [{ name: "Apex Digital Solutions (Pvt) Ltd" }] }]
    }
  },
  {
    ocid: "ocds-lk-2026-NWSDB-0305",
    refNo: "NWSDB/WSP/2026/88",
    title: "Supply of PVC Distribution Pipes & Fittings — Western North",
    entity: "National Water Supply & Drainage Board",
    cpv: "45000000-7",
    cpvLabel: "Civil Engineering & Road Construction",
    supplier: "Ceylon Polymer Industries PLC",
    awardAmountLkr: 41200000,
    cpiBaselineLkr: 39800000,
    bidWindowDays: 21,
    bidderCount: 5,
    riskScore: 0.21,
    riskLevel: "LOW",
    cardinalFlags: [
      "PASS: Compliant 21-day competitive bidding window",
      "PASS: Award within +3.5% of CPI-adjusted market baseline"
    ],
    okfTriples: [
      "(Contract:NWSDB/WSP/2026/88) -[status]-> (Verified_Within_CPV_Peer_Bounds)"
    ],
    ocdsJson: {
      ocid: "ocds-lk-2026-NWSDB-0305",
      tag: ["award"],
      tender: { id: "NWSDB/WSP/2026/88", mainProcurementCategory: "goods", numberOfTenderers: 5, tenderPeriod: { durationInDays: 21 } },
      awards: [{ value: { amount: 41200000, currency: "LKR" }, suppliers: [{ name: "Ceylon Polymer Industries PLC" }] }]
    }
  }
];