package main

import (
	"encoding/json"
	"fmt"
	"log"
	"net/http"
)

func completion(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Stream bool
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid fixture request", http.StatusBadRequest)
		return
	}
	base := `"id":"lab-completion","created":1,"model":"fixture-model"`
	usage := `"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}`
	if req.Stream {
		w.Header().Set("Content-Type", "text/event-stream")
		for _, choice := range []string{
			`"choices":[{"index":0,"delta":{"role":"assistant","content":"LAB_FIXTURE_OK"},"finish_reason":null}]`,
			`"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]`,
			`"choices":[],` + usage,
		} {
			fmt.Fprintf(w, "data: {%s,\"object\":\"chat.completion.chunk\",%s}\n\n", base, choice)
		}
		fmt.Fprint(w, "data: [DONE]\n\n")
		return
	}
	w.Header().Set("Content-Type", "application/json")
	fmt.Fprintf(w, `{%s,"object":"chat.completion","choices":[{"index":0,"message":{"role":"assistant","content":"LAB_FIXTURE_OK"},"finish_reason":"stop"}],%s}`, base, usage)
}

func main() {
	http.HandleFunc("GET /health", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	http.HandleFunc("POST /v1/chat/completions", completion)
	log.Fatal(http.ListenAndServe(":8080", nil))
}
