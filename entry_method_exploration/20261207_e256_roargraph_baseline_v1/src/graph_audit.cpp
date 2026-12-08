#include <algorithm>
#include <cstdint>
#include <fstream>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <vector>

void read_words(std::istream& stream, uint32_t* data, size_t count) {
    if (!stream.read(reinterpret_cast<char*>(data), count*sizeof(*data))) {
        throw std::runtime_error("incomplete graph file");
    }
}

int main(int argc, char** argv) {
    try {
        if (argc != 2) throw std::runtime_error("graph file required");
        std::ifstream stream(argv[1], std::ios::binary);
        uint32_t entry, n;
        read_words(stream, &entry, 1);
        read_words(stream, &n, 1);
        if (entry >= n) throw std::runtime_error("invalid graph entry");
        std::vector<uint64_t> offsets(size_t(n)+1);
        std::vector<uint32_t> neighbors;
        const auto size = std::filesystem::file_size(argv[1]);
        if (size < 8+4*uint64_t(n) || size % 4 != 0) throw std::runtime_error("invalid graph length");
        neighbors.reserve((size-8)/4-n);
        uint32_t minimum = UINT32_MAX, maximum = 0;
        uint64_t repeated_edges = 0, self_edges = 0;
        std::vector<uint32_t> row(70);
        for (uint32_t node = 0; node < n; ++node) {
            uint32_t degree;
            read_words(stream, &degree, 1);
            if (degree > row.size()) throw std::runtime_error("degree exceeds upstream 2M bound");
            read_words(stream, row.data(), degree);
            const auto end = row.begin()+degree;
            for (auto it = row.begin(); it != end; ++it) {
                if (*it >= n) throw std::runtime_error("neighbor outside base IDs");
                self_edges += *it == node;
            }
            std::sort(row.begin(), end);
            for (uint32_t j = 1; j < degree; ++j) repeated_edges += row[j-1] == row[j];
            neighbors.insert(neighbors.end(), row.begin(), end);
            offsets[node+1] = neighbors.size();
            minimum = std::min(minimum, degree);
            maximum = std::max(maximum, degree);
        }
        if (stream.peek() != EOF) throw std::runtime_error("trailing graph data");
        std::vector<uint8_t> visited(n);
        std::vector<uint32_t> queue;
        queue.push_back(entry);
        visited[entry] = 1;
        for (size_t head = 0; head < queue.size(); ++head) {
            const auto v = queue[head];
            for (auto j = offsets[v]; j < offsets[v+1]; ++j) {
                const auto u = neighbors[j];
                if (!visited[u]) {
                    visited[u] = 1;
                    queue.push_back(u);
                }
            }
        }
        std::cout << "{\"entry\":" << entry << ",\"vertices\":" << n
                  << ",\"edges\":" << neighbors.size() << ",\"reachable\":" << queue.size()
                  << ",\"min_degree\":" << minimum << ",\"max_degree\":" << maximum
                  << ",\"self_edges\":" << self_edges << ",\"repeated_edges\":" << repeated_edges << "}\n";
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
