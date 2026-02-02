FROM ubuntu:latest

# Beispiel: Unity headless server oder dein dedizierter Server
# Kopiere dein Server-Binary in /opt/sof2server
WORKDIR /opt/sof2server
COPY ./server_binary ./server_binary
RUN chmod +x ./server_binary

# Beispiel: expose TCP/UDP port
EXPOSE 7777/udp
EXPOSE 8080/tcp

# Default entrypoint (kann bei Start überschrieben werden)
ENTRYPOINT ["./server_binary"]
