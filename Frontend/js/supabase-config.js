/**
 * Supabase Relational + pgvector Client Bridge
 * Replace SUPABASE_URL and SUPABASE_ANON_KEY with your Vercel Environment Variables
 */
const SUPABASE_CONFIG = {
  url: window.ENV_SUPABASE_URL || "https://your-project-ref.supabase.co",
  anonKey: window.ENV_SUPABASE_ANON_KEY || "your-public-anon-key",
  tables: {
    contracts: "ocds_contracts",
    cpvClusters: "cpv_document_clusters",
    okfTriples: "okf_knowledge_triples",
    auditLogs: "ai_audit_reviews"
  },
  rpc: {
    semanticSearch: "match_procurement_okf_vectors" // pgvector cosine similarity RPC
  }
};

const SupabaseBridge = {
  isConfigured() {
    return !SUPABASE_CONFIG.url.includes("your-project-ref");
  },

  async fetchContracts() {
    if (!this.isConfigured()) {
      return window.SEED_CONTRACTS; // Fallback to local OCDS 1.1 seed data
    }
    const res = await fetch(`${SUPABASE_CONFIG.url}/rest/v1/${SUPABASE_CONFIG.tables.contracts}?select=*&order=risk_score.desc`, {
      headers: {
        apikey: SUPABASE_CONFIG.anonKey,
        Authorization: `Bearer ${SUPABASE_CONFIG.anonKey}`
      }
    });
    return res.ok ? await res.json() : window.SEED_CONTRACTS;
  },

  async queryPgVectorOKF(queryText, contractId) {
    if (!this.isConfigured()) {
      return null; // Handled by deterministic OKF local explainer in app.js
    }
    const res = await fetch(`${SUPABASE_CONFIG.url}/rest/v1/rpc/${SUPABASE_CONFIG.rpc.semanticSearch}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        apikey: SUPABASE_CONFIG.anonKey,
        Authorization: `Bearer ${SUPABASE_CONFIG.anonKey}`
      },
      body: JSON.stringify({ query_text: queryText, filter_ocid: contractId, match_count: 5 })
    });
    return res.ok ? await res.json() : null;
  }
};