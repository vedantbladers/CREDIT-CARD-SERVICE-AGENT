package handler

import (
	"bytes"
	"fmt"
	"io"
	"log"
	"net/http"
	"time"

	"credit-card-service/go-gateway/internal/config"
	"credit-card-service/go-gateway/internal/response"
	"github.com/go-chi/chi/v5"
)

type EscalationsHandler struct {
	cfg        *config.Config
	httpClient *http.Client
}

func NewEscalationsHandler(cfg *config.Config) *EscalationsHandler {
	return &EscalationsHandler{
		cfg: cfg,
		httpClient: &http.Client{
			Timeout: 15 * time.Second,
		},
	}
}

// ListEscalations forwards GET /api/escalations to the FastAPI agent
func (h *EscalationsHandler) ListEscalations(w http.ResponseWriter, r *http.Request) {
	targetURL := fmt.Sprintf("%s/escalations", h.cfg.AgentServiceURL)
	if r.URL.RawQuery != "" {
		targetURL = fmt.Sprintf("%s?%s", targetURL, r.URL.RawQuery)
	}

	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, targetURL, nil)
	if err != nil {
		response.Error(w, http.StatusInternalServerError, "InternalServerError", "Failed to create upstream request")
		return
	}

	resp, err := h.httpClient.Do(req)
	if err != nil {
		log.Printf("[Gateway Error] Upstream call to %s failed: %v", targetURL, err)
		response.Error(w, http.StatusBadGateway, "BadGateway", fmt.Sprintf("Failed to reach FastAPI agent: %v", err))
		return
	}
	defer resp.Body.Close()

	respBytes, err := io.ReadAll(resp.Body)
	if err != nil {
		response.Error(w, http.StatusInternalServerError, "InternalServerError", "Failed to read upstream response")
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(resp.StatusCode)
	w.Write(respBytes)
}

// ResolveEscalation forwards POST /api/escalations/{id}/resolve to the FastAPI agent
func (h *EscalationsHandler) ResolveEscalation(w http.ResponseWriter, r *http.Request) {
	escalationID := chi.URLParam(r, "id")
	if escalationID == "" {
		response.Error(w, http.StatusBadRequest, "BadRequest", "Missing escalation ID in route")
		return
	}

	bodyBytes, err := io.ReadAll(r.Body)
	if err != nil {
		response.Error(w, http.StatusBadRequest, "BadRequest", "Failed to read request body")
		return
	}
	defer r.Body.Close()

	targetURL := fmt.Sprintf("%s/escalations/%s/resolve", h.cfg.AgentServiceURL, escalationID)
	req, err := http.NewRequestWithContext(r.Context(), http.MethodPost, targetURL, bytes.NewBuffer(bodyBytes))
	if err != nil {
		response.Error(w, http.StatusInternalServerError, "InternalServerError", "Failed to create upstream request")
		return
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := h.httpClient.Do(req)
	if err != nil {
		log.Printf("[Gateway Error] Upstream call to %s failed: %v", targetURL, err)
		response.Error(w, http.StatusBadGateway, "BadGateway", fmt.Sprintf("Failed to reach FastAPI agent: %v", err))
		return
	}
	defer resp.Body.Close()

	respBytes, err := io.ReadAll(resp.Body)
	if err != nil {
		response.Error(w, http.StatusInternalServerError, "InternalServerError", "Failed to read upstream response")
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(resp.StatusCode)
	w.Write(respBytes)
}
