#include <deal.II/base/quadrature_lib.h>
#include <deal.II/base/utilities.h>
#include <deal.II/dofs/dof_handler.h>
#include <deal.II/dofs/dof_tools.h>
#include <deal.II/fe/fe_q.h>
#include <deal.II/fe/fe_simplex_p.h>
#include <deal.II/fe/fe_values.h>
#include <deal.II/grid/grid_in.h>
#include <deal.II/grid/tria.h>
#include <deal.II/lac/dynamic_sparsity_pattern.h>
#include <deal.II/lac/full_matrix.h>
#include <deal.II/lac/solver_control.h>
#include <deal.II/lac/solver_gmres.h>
#include <deal.II/lac/sparse_direct.h>
#include <deal.II/lac/sparse_ilu.h>
#include <deal.II/lac/sparse_matrix.h>
#include <deal.II/lac/sparsity_pattern.h>
#include <deal.II/lac/vector.h>
#include <deal.II/numerics/data_out.h>
#include <deal.II/numerics/vector_tools.h>

#include <nlohmann/json.hpp>

#include <cmath>
#include <complex>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;
using json = nlohmann::json;
using namespace dealii;

struct BoundaryMaterial
{
  types::boundary_id id = 0;
  std::string        name;
  std::string        model; // "rigid", "normalized_admittance", "frequency_table", "porous_efm", "slotted_resonant", "radiation_aperture"
  std::complex<double> const_admittance{0.0, 0.0};
  std::vector<std::pair<double, std::complex<double>>> freq_table;
  double flow_resistivity   = 0.0;
  double thickness_m        = 0.0;
  double open_area_ratio    = 0.35;
  double slat_thickness_m   = 0.012;
  double slot_width_m       = 0.013;
  double effective_radius_m = 0.85;
  double gap_depth_m        = 0.0;
  double gap_width_m        = 0.12;

  std::complex<double> evaluate_admittance(const double freq_hz,
                                           const double rho0,
                                           const double c0) const
  {
    if (model == "rigid")
      return {0.0, 0.0};

    if (model == "normalized_admittance")
      return const_admittance;

    if (model == "frequency_table" && !freq_table.empty())
      {
        if (freq_hz <= freq_table.front().first)
          return freq_table.front().second;
        if (freq_hz >= freq_table.back().first)
          return freq_table.back().second;
        for (size_t i = 0; i + 1 < freq_table.size(); ++i)
          {
            const double f0 = freq_table[i].first;
            const double f1 = freq_table[i + 1].first;
            if (freq_hz >= f0 && freq_hz <= f1)
              {
                const double t = (freq_hz - f0) / (f1 - f0);
                return (1.0 - t) * freq_table[i].second + t * freq_table[i + 1].second;
              }
          }
      }

    if (model == "porous_efm" && flow_resistivity > 0.0 && thickness_m > 0.0)
      {
        // Miki (1990) empirical equivalent-fluid model for rigidly backed porous layer
        const double X = freq_hz / flow_resistivity;
        const double z_r = 1.0 + 0.070 * std::pow(X, -0.632);
        const double z_i = -0.107 * std::pow(X, -0.632);
        const std::complex<double> Zc = rho0 * c0 * std::complex<double>(z_r, z_i);

        const double omega = 2.0 * numbers::PI * freq_hz;
        const double k0 = omega / c0;
        const double alpha = k0 * 0.160 * std::pow(X, -0.618);
        const double beta  = k0 * (1.0 + 0.109 * std::pow(X, -0.618));
        const std::complex<double> gamma(alpha, beta); // propagation constant

        // Rigidly backed surface impedance: Z_s = Z_c * coth(gamma * d)
        const std::complex<double> gd = gamma * thickness_m;
        const std::complex<double> coth_gd = std::cosh(gd) / std::sinh(gd);
        const std::complex<double> Zs = Zc * coth_gd;
        return (rho0 * c0) / Zs;
      }

    if (model == "slotted_resonant" && open_area_ratio > 0.0 && flow_resistivity > 0.0 && thickness_m > 0.0)
      {
        // Slotted wood-slat Helmholtz resonator backed by Miki porous felt/wool (ISS-41)
        const double omega = 2.0 * numbers::PI * freq_hz;
        const double eta   = 1.81e-5; // dynamic viscosity of air (Pa*s)
        const double t_eff = slat_thickness_m + 0.85 * slot_width_m;
        const double r_slot = std::sqrt(2.0 * omega * rho0 * eta) * (slat_thickness_m / slot_width_m + 2.0);
        const std::complex<double> Z_slat(r_slot / open_area_ratio, (omega * rho0 * t_eff) / open_area_ratio);

        const double X = freq_hz / flow_resistivity;
        const double z_r = 1.0 + 0.070 * std::pow(X, -0.632);
        const double z_i = -0.107 * std::pow(X, -0.632);
        const std::complex<double> Zc = rho0 * c0 * std::complex<double>(z_r, z_i);
        const double k0 = omega / c0;
        const double alpha = k0 * 0.160 * std::pow(X, -0.618);
        const double beta  = k0 * (1.0 + 0.109 * std::pow(X, -0.618));
        const std::complex<double> gd = std::complex<double>(alpha, beta) * thickness_m;
        const std::complex<double> Z_back = Zc * (std::cosh(gd) / std::sinh(gd));

        return (rho0 * c0) / (Z_slat + Z_back);
      }

    if (model == "radiation_aperture" && open_area_ratio > 0.0 && effective_radius_m > 0.0)
      {
        // Open or tilted (Kipp) window radiating into exterior half-space
        const double omega = 2.0 * numbers::PI * freq_hz;
        const double k0    = omega / c0;
        const double x     = k0 * effective_radius_m;
        const double r1    = (x * x) / (2.0 + x * x);
        const double x1    = ((8.0 / (3.0 * numbers::PI)) * x) / (1.0 + (16.0 / (3.0 * numbers::PI * numbers::PI)) * x * x);
        const std::complex<double> Z_rad = rho0 * c0 * std::complex<double>(r1, x1);

        std::complex<double> Z_slit(0.0, 0.0);
        if (open_area_ratio < 0.999 && gap_depth_m > 0.0 && gap_width_m > 0.0)
          {
            const double eta    = 1.81e-5;
            const double t_eff  = gap_depth_m + 0.85 * gap_width_m;
            const double r_visc = std::sqrt(2.0 * omega * rho0 * eta) * (gap_depth_m / gap_width_m + 2.0);
            Z_slit = std::complex<double>(r_visc / open_area_ratio, (omega * rho0 * t_eff) / open_area_ratio);
          }
        return (rho0 * c0) / (Z_slit + Z_rad);
      }

    return {0.0, 0.0};
  }
};

struct SourceSpec
{
  std::string id;
  Point<3>    position;
  double      volume_velocity = 1.0e-3;
  double      sigma           = 0.15;
};

struct ProbeSpec
{
  std::string id;
  Point<3>    position;
};

// Export a scalar SparseMatrix<double> in MatrixMarket coordinate format for ROM consumption.
void write_matrix_market(const SparseMatrix<double> &mat, const fs::path &path)
{
  std::ofstream out(path);
  out << "%%MatrixMarket matrix coordinate real general\n";
  out << mat.m() << " " << mat.n() << " " << mat.n_nonzero_elements() << "\n";
  out << std::setprecision(15);
  for (auto it = mat.begin(); it != mat.end(); ++it)
    out << (it->row() + 1) << " " << (it->column() + 1) << " " << it->value() << "\n";
}

void write_vector_csv(const Vector<double> &vec, const fs::path &path)
{
  std::ofstream out(path);
  out << std::setprecision(15);
  for (unsigned int i = 0; i < vec.size(); ++i)
    out << vec[i] << "\n";
}

class HelmholtzSolver
{
public:
  explicit HelmholtzSolver(const fs::path &sim_config_path)
  {
    load_config(sim_config_path);
  }

  void run()
  {
    load_mesh();
    setup_system();
    assemble_affine_operators();

    fs::create_directories(output_dir);

    if (export_rom_snapshots)
      export_affine_matrices();

    json metrics;
    metrics["case_name"] = case_name;
    metrics["n_dofs"]    = dof_handler.n_dofs();
    metrics["n_cells"]   = triangulation.n_active_cells();
    metrics["mesh_type"] = is_hex ? "hex" : "tet";
    metrics["frequencies_hz"] = frequencies_hz;
    metrics["probes"] = json::array();

    std::vector<std::vector<double>> probe_spl(probes.size());
    std::vector<std::vector<double>> probe_p_real(probes.size());
    std::vector<std::vector<double>> probe_p_imag(probes.size());
    std::vector<double>              domain_rms_spl;

    std::ofstream snap_real_out;
    std::ofstream snap_imag_out;
    if (export_rom_snapshots)
      {
        snap_real_out.open(output_dir / "snapshots_real.csv");
        snap_imag_out.open(output_dir / "snapshots_imag.csv");
        snap_real_out << std::setprecision(12);
        snap_imag_out << std::setprecision(12);
      }

    for (size_t idx = 0; idx < frequencies_hz.size(); ++idx)
      {
        const double freq_hz = frequencies_hz[idx];
        Vector<double> p_real(dof_handler.n_dofs());
        Vector<double> p_imag(dof_handler.n_dofs());

        solve_frequency(freq_hz, p_real, p_imag);

        // Compute domain RMS SPL (p_ref = 20e-6 Pa, RMS = |p| / sqrt(2))
        double sum_sq = 0.0;
        for (unsigned int i = 0; i < dof_handler.n_dofs(); ++i)
          sum_sq += 0.5 * (p_real[i] * p_real[i] + p_imag[i] * p_imag[i]);
        const double p_rms = std::sqrt(sum_sq / static_cast<double>(dof_handler.n_dofs()));
        const double spl_rms = 20.0 * std::log10(std::max(p_rms, 1.0e-12) / 20.0e-6);
        domain_rms_spl.push_back(spl_rms);

        // Evaluate probes
        for (size_t pidx = 0; pidx < probes.size(); ++pidx)
          {
            const double pr = VectorTools::point_value(dof_handler, p_real, probes[pidx].position);
            const double pi = VectorTools::point_value(dof_handler, p_imag, probes[pidx].position);
            const double p_mag = std::hypot(pr, pi);
            const double spl   = 20.0 * std::log10(std::max(p_mag / std::sqrt(2.0), 1.0e-12) / 20.0e-6);
            probe_p_real[pidx].push_back(pr);
            probe_p_imag[pidx].push_back(pi);
            probe_spl[pidx].push_back(spl);
          }

        if (write_vtu)
          output_vtu(idx, freq_hz, p_real, p_imag);

        if (export_rom_snapshots)
          {
            for (unsigned int i = 0; i < p_real.size(); ++i)
              {
                if (i > 0)
                  {
                    snap_real_out << ",";
                    snap_imag_out << ",";
                  }
                snap_real_out << p_real[i];
                snap_imag_out << p_imag[i];
              }
            snap_real_out << "\n";
            snap_imag_out << "\n";
          }

        std::cout << "f = " << std::setw(6) << std::fixed << std::setprecision(1) << freq_hz
                  << " Hz | Domain RMS SPL = " << std::setw(6) << std::setprecision(2) << spl_rms << " dB";
        if (!probes.empty())
          std::cout << " | " << probes[0].id << " = " << probe_spl[0].back() << " dB";
        std::cout << std::endl;
      }

    metrics["domain_rms_spl_db"] = domain_rms_spl;
    for (size_t pidx = 0; pidx < probes.size(); ++pidx)
      {
        metrics["probes"].push_back({
          {"id", probes[pidx].id},
          {"position_m", {probes[pidx].position[0], probes[pidx].position[1], probes[pidx].position[2]}},
          {"spl_db", probe_spl[pidx]},
          {"p_real", probe_p_real[pidx]},
          {"p_imag", probe_p_imag[pidx]}
        });
      }

    std::ofstream metrics_out(output_dir / "spl_metrics.json");
    metrics_out << std::setw(2) << metrics << "\n";
    std::cout << "\nSaved metrics to " << (output_dir / "spl_metrics.json") << std::endl;
  }

private:
  void load_config(const fs::path &sim_path)
  {
    std::ifstream sim_in(sim_path);
    if (!sim_in)
      throw std::runtime_error("Cannot open simulation config: " + sim_path.string());
    const json sim = json::parse(sim_in);

    const fs::path sim_dir = fs::absolute(sim_path).parent_path();
    auto resolve_path = [&sim_dir](const std::string &raw) -> fs::path {
      fs::path p(raw);
      return p.is_absolute() ? p : (sim_dir / p).lexically_normal();
    };

    case_name            = sim.at("case_name").get<std::string>();
    mesh_path            = resolve_path(sim.at("mesh_path").get<std::string>());
    materials_path       = resolve_path(sim.at("materials_path").get<std::string>());
    output_dir           = resolve_path(sim.at("output_dir").get<std::string>());
    fe_degree            = sim.value("fe_degree", 1u);
    linear_solver        = sim.value("linear_solver", std::string("auto"));
    frequencies_hz       = sim.at("frequencies_hz").get<std::vector<double>>();
    if (sim.contains("export"))
      {
        write_vtu            = sim["export"].value("write_vtu", true);
        export_rom_snapshots = sim["export"].value("export_rom_snapshots", false);
      }

    for (const auto &s : sim.at("sources"))
      {
        SourceSpec spec;
        spec.id              = s.at("id").get<std::string>();
        const auto pos       = s.at("position_m").get<std::vector<double>>();
        spec.position        = Point<3>(pos[0], pos[1], pos[2]);
        spec.volume_velocity = s.at("volume_velocity_m3_s").get<double>();
        spec.sigma           = s.value("gaussian_sigma_m", 0.15);
        sources.push_back(spec);
      }

    if (sim.contains("probes"))
      {
        for (const auto &p : sim.at("probes"))
          {
            ProbeSpec spec;
            spec.id        = p.at("id").get<std::string>();
            const auto pos = p.at("position_m").get<std::vector<double>>();
            spec.position  = Point<3>(pos[0], pos[1], pos[2]);
            probes.push_back(spec);
          }
      }

    std::ifstream mat_in(materials_path);
    if (!mat_in)
      throw std::runtime_error("Cannot open materials config: " + materials_path.string());
    const json mat = json::parse(mat_in);

    c0               = mat.at("air").at("speed_of_sound_m_s").get<double>();
    rho0             = mat.at("air").at("density_kg_m3").get<double>();
    air_alpha_per_hz = mat.at("air").value("attenuation_alpha_np_per_m_hz", 0.0);

    for (const auto &b : mat.at("boundaries"))
      {
        BoundaryMaterial bm;
        bm.id    = static_cast<types::boundary_id>(b.at("physical_id").get<unsigned int>());
        bm.name  = b.at("name").get<std::string>();
        bm.model = b.at("model").get<std::string>();
        if (bm.model == "normalized_admittance")
          {
            bm.const_admittance = {
              b.at("normalized_admittance").at("real").get<double>(),
              b.at("normalized_admittance").at("imag").get<double>()
            };
          }
        else if (bm.model == "frequency_table")
          {
            for (const auto &row : b.at("frequency_table"))
              {
                bm.freq_table.emplace_back(
                  row.at("freq_hz").get<double>(),
                  std::complex<double>(row.at("admittance_real").get<double>(),
                                       row.at("admittance_imag").get<double>()));
              }
          }
        else if (bm.model == "porous_efm")
          {
            bm.flow_resistivity = b.at("porous_efm").at("flow_resistivity_pa_s_m2").get<double>();
            bm.thickness_m      = b.at("porous_efm").at("thickness_m").get<double>();
          }
        else if (bm.model == "slotted_resonant")
          {
            const auto &sr      = b.at("slotted_resonant");
            bm.open_area_ratio  = sr.at("open_area_ratio").get<double>();
            bm.slat_thickness_m = sr.at("slat_thickness_m").get<double>();
            bm.slot_width_m     = sr.at("slot_width_m").get<double>();
            bm.flow_resistivity = sr.at("backing_flow_resistivity_pa_s_m2").get<double>();
            bm.thickness_m      = sr.at("backing_thickness_m").get<double>();
          }
        else if (bm.model == "radiation_aperture")
          {
            const auto &ra        = b.at("radiation_aperture");
            bm.open_area_ratio    = ra.at("open_area_ratio").get<double>();
            bm.effective_radius_m = ra.at("effective_radius_m").get<double>();
            bm.gap_depth_m        = ra.at("gap_depth_m").get<double>();
            bm.gap_width_m        = ra.at("gap_width_m").get<double>();
          }
        boundary_materials[bm.id] = bm;
      }
  }

  void load_mesh()
  {
    GridIn<3> grid_in;
    grid_in.attach_triangulation(triangulation);
    std::ifstream in(mesh_path);
    if (!in)
      throw std::runtime_error("Cannot open mesh: " + mesh_path.string());
    grid_in.read_msh(in);

    is_hex = triangulation.all_reference_cells_are_hyper_cube();
    std::cout << "Loaded mesh: " << mesh_path.filename()
              << " (" << triangulation.n_active_cells() << " "
              << (is_hex ? "hex" : "simplex") << " cells)" << std::endl;

    // Collect boundary IDs actually present in mesh
    for (const auto &cell : triangulation.active_cell_iterators())
      for (const auto &face : cell->face_iterators())
        if (face->at_boundary())
          mesh_boundary_ids.insert(face->boundary_id());

    std::cout << "Boundary IDs in mesh:";
    for (const auto bid : mesh_boundary_ids)
      std::cout << " " << bid;
    std::cout << std::endl;
  }

  void setup_system()
  {
    if (is_hex)
      {
        fe             = std::make_unique<FE_Q<3>>(fe_degree);
        quadrature     = std::make_unique<QGauss<3>>(fe_degree + 1);
        face_quadrature = std::make_unique<QGauss<2>>(fe_degree + 1);
      }
    else
      {
        fe             = std::make_unique<FE_SimplexP<3>>(fe_degree);
        quadrature     = std::make_unique<QGaussSimplex<3>>(fe_degree + 1);
        face_quadrature = std::make_unique<QGaussSimplex<2>>(fe_degree + 1);
      }

    dof_handler.reinit(triangulation);
    dof_handler.distribute_dofs(*fe);

    const unsigned int n_dofs = dof_handler.n_dofs();
    std::cout << "Scalar DoFs: " << n_dofs << " (2x real/imag system = " << 2 * n_dofs << ")" << std::endl;

    // Scalar sparsity pattern (for K, M, B_j)
    DynamicSparsityPattern dsp(n_dofs, n_dofs);
    DoFTools::make_sparsity_pattern(dof_handler, dsp);
    scalar_sparsity.copy_from(dsp);

    K_matrix.reinit(scalar_sparsity);
    M_matrix.reinit(scalar_sparsity);
    for (const auto bid : mesh_boundary_ids)
      B_matrices[bid].reinit(scalar_sparsity);

    source_shape_rhs.reinit(n_dofs);
    probe_shape_rhs.assign(probes.size(), Vector<double>(n_dofs));

    // 2x2 real-imag coupled sparsity pattern
    DynamicSparsityPattern block_dsp(2 * n_dofs, 2 * n_dofs);
    for (unsigned int row = 0; row < n_dofs; ++row)
      {
        for (auto it = scalar_sparsity.begin(row); it != scalar_sparsity.end(row); ++it)
          {
            const unsigned int col = it->column();
            block_dsp.add(row, col);
            block_dsp.add(row, col + n_dofs);
            block_dsp.add(row + n_dofs, col);
            block_dsp.add(row + n_dofs, col + n_dofs);
          }
      }
    coupled_sparsity.copy_from(block_dsp);
    system_matrix.reinit(coupled_sparsity);
    system_rhs.reinit(2 * n_dofs);
  }

  void assemble_affine_operators()
  {
    FEValues<3>     fe_values(*fe, *quadrature, update_values | update_gradients | update_quadrature_points | update_JxW_values);
    FEFaceValues<3> fe_face_values(*fe, *face_quadrature, update_values | update_JxW_values);

    const unsigned int dofs_per_cell = fe->n_dofs_per_cell();
    FullMatrix<double> cell_K(dofs_per_cell, dofs_per_cell);
    FullMatrix<double> cell_M(dofs_per_cell, dofs_per_cell);
    FullMatrix<double> face_B(dofs_per_cell, dofs_per_cell);
    Vector<double>     cell_rhs(dofs_per_cell);
    std::vector<Vector<double>> cell_probe_rhs(probes.size(), Vector<double>(dofs_per_cell));
    std::vector<types::global_dof_index> local_dof_indices(dofs_per_cell);

    for (const auto &cell : dof_handler.active_cell_iterators())
      {
        fe_values.reinit(cell);
        cell_K   = 0.0;
        cell_M   = 0.0;
        cell_rhs = 0.0;
        for (auto &v : cell_probe_rhs)
          v = 0.0;

        for (const unsigned int q : fe_values.quadrature_point_indices())
          {
            const double JxW = fe_values.JxW(q);
            const Point<3> &xq = fe_values.quadrature_point(q);

            // Evaluate regularized source density q(x)
            double q_val = 0.0;
            for (const auto &src : sources)
              {
                const double r2   = xq.distance_square(src.position);
                const double s2   = src.sigma * src.sigma;
                const double norm = std::pow(2.0 * numbers::PI * s2, -1.5);
                q_val += src.volume_velocity * norm * std::exp(-0.5 * r2 / s2);
              }

            // Evaluate regularized listener probe kernels g_m(x) (sigma = 0.15 m)
            constexpr double p_sigma2 = 0.15 * 0.15;
            const double p_norm = std::pow(2.0 * numbers::PI * p_sigma2, -1.5);
            std::vector<double> p_vals(probes.size(), 0.0);
            for (size_t pidx = 0; pidx < probes.size(); ++pidx)
              {
                const double r2 = xq.distance_square(probes[pidx].position);
                p_vals[pidx] = p_norm * std::exp(-0.5 * r2 / p_sigma2);
              }

            for (unsigned int i = 0; i < dofs_per_cell; ++i)
              {
                const double phi_i = fe_values.shape_value(i, q);
                const Tensor<1, 3> grad_i = fe_values.shape_grad(i, q);
                cell_rhs(i) += q_val * phi_i * JxW;
                for (size_t pidx = 0; pidx < probes.size(); ++pidx)
                  cell_probe_rhs[pidx](i) += p_vals[pidx] * phi_i * JxW;

                for (unsigned int j = 0; j < dofs_per_cell; ++j)
                  {
                    cell_K(i, j) += (grad_i * fe_values.shape_grad(j, q)) * JxW;
                    cell_M(i, j) += (phi_i * fe_values.shape_value(j, q)) * JxW;
                  }
              }
          }

        cell->get_dof_indices(local_dof_indices);
        for (unsigned int i = 0; i < dofs_per_cell; ++i)
          {
            source_shape_rhs(local_dof_indices[i]) += cell_rhs(i);
            for (size_t pidx = 0; pidx < probes.size(); ++pidx)
              probe_shape_rhs[pidx](local_dof_indices[i]) += cell_probe_rhs[pidx](i);
            for (unsigned int j = 0; j < dofs_per_cell; ++j)
              {
                K_matrix.add(local_dof_indices[i], local_dof_indices[j], cell_K(i, j));
                M_matrix.add(local_dof_indices[i], local_dof_indices[j], cell_M(i, j));
              }
          }

        // Boundary mass matrices per Physical Surface ID
        for (const auto face_no : cell->face_indices())
          {
            const auto face = cell->face(face_no);
            if (!face->at_boundary())
              continue;

            const types::boundary_id bid = face->boundary_id();
            fe_face_values.reinit(cell, face_no);
            face_B = 0.0;

            for (const unsigned int q : fe_face_values.quadrature_point_indices())
              {
                const double JxW = fe_face_values.JxW(q);
                for (unsigned int i = 0; i < dofs_per_cell; ++i)
                  for (unsigned int j = 0; j < dofs_per_cell; ++j)
                    face_B(i, j) += fe_face_values.shape_value(i, q) *
                                    fe_face_values.shape_value(j, q) * JxW;
              }

            auto &B_mat = B_matrices.at(bid);
            for (unsigned int i = 0; i < dofs_per_cell; ++i)
              for (unsigned int j = 0; j < dofs_per_cell; ++j)
                if (face_B(i, j) != 0.0)
                  B_mat.add(local_dof_indices[i], local_dof_indices[j], face_B(i, j));
          }
      }
  }

  void export_affine_matrices()
  {
    const fs::path rom_dir = output_dir / "rom_operators";
    fs::create_directories(rom_dir);
    write_matrix_market(K_matrix, rom_dir / "K.mtx");
    write_matrix_market(M_matrix, rom_dir / "M.mtx");
    for (const auto &[bid, B_mat] : B_matrices)
      write_matrix_market(B_mat, rom_dir / ("B_" + std::to_string(bid) + ".mtx"));
    write_vector_csv(source_shape_rhs, rom_dir / "source_shape_rhs.csv");
    for (size_t pidx = 0; pidx < probes.size(); ++pidx)
      write_vector_csv(probe_shape_rhs[pidx], rom_dir / ("probe_" + probes[pidx].id + "_rhs.csv"));

    // Export physical 3D coordinates of every scalar DoF for exact full-basis ROM interpolation (ISS-49)
    const unsigned int n_dofs = dof_handler.n_dofs();
    std::vector<Point<3>> dof_coords(n_dofs);
    const Quadrature<3> support_quad(fe->get_unit_support_points());
    FEValues<3> fe_support(*fe, support_quad, update_quadrature_points);
    std::vector<types::global_dof_index> local_dof_indices(fe->n_dofs_per_cell());
    for (const auto &cell : dof_handler.active_cell_iterators())
      {
        fe_support.reinit(cell);
        cell->get_dof_indices(local_dof_indices);
        for (unsigned int i = 0; i < local_dof_indices.size(); ++i)
          dof_coords[local_dof_indices[i]] = fe_support.quadrature_point(i);
      }
    std::ofstream coords_out(rom_dir / "dof_coords.csv");
    coords_out << std::setprecision(10);
    for (unsigned int i = 0; i < n_dofs; ++i)
      coords_out << dof_coords[i][0] << "," << dof_coords[i][1] << "," << dof_coords[i][2] << "\n";

    std::cout << "Exported affine FEM operators for ROM to " << rom_dir << std::endl;
  }

  void solve_frequency(const double freq_hz, Vector<double> &p_real, Vector<double> &p_imag)
  {
    const unsigned int n_dofs = dof_handler.n_dofs();
    const double omega = 2.0 * numbers::PI * freq_hz;
    const double kr    = omega / c0;
    const double ki    = air_alpha_per_hz * freq_hz; // lossy wavenumber k_tilde = kr - i*ki

    system_matrix = 0.0;
    system_rhs    = 0.0;

    // Evaluate boundary admittances at this frequency
    std::map<types::boundary_id, std::complex<double>> beta_map;
    for (const auto bid : mesh_boundary_ids)
      {
        auto it = boundary_materials.find(bid);
        if (it != boundary_materials.end())
          beta_map[bid] = it->second.evaluate_admittance(freq_hz, rho0, c0);
        else
          beta_map[bid] = {0.0, 0.0};
      }

    const double k2_real = kr * kr - ki * ki;
    const double k2_imag = 2.0 * kr * ki;

    // Assemble 2x2 real-imag block system:
    //   [ A_r  -A_i ] [ p_r ] = [ f_r ]
    //   [ A_i   A_r ] [ p_i ]   [ f_i ]
    // with A_r = K - (kr^2 - ki^2) M - kr * sum(beta_i * B_j)
    //      A_i = 2*kr*ki M + kr * sum(beta_r * B_j)
    for (unsigned int row = 0; row < n_dofs; ++row)
      {
        auto it_K = K_matrix.begin(row);
        auto it_M = M_matrix.begin(row);
        for (; it_K != K_matrix.end(row); ++it_K, ++it_M)
          {
            const unsigned int col = it_K->column();
            double ar = it_K->value() - k2_real * it_M->value();
            double ai = k2_imag * it_M->value();

            for (const auto &[bid, B_mat] : B_matrices)
              {
                const double b_val = B_mat.el(row, col);
                if (b_val != 0.0)
                  {
                    const auto beta = beta_map[bid];
                    ar -= kr * beta.imag() * b_val;
                    ai += kr * beta.real() * b_val;
                  }
              }

            system_matrix.set(row, col, ar);
            system_matrix.set(row, col + n_dofs, -ai);
            system_matrix.set(row + n_dofs, col, ai);
            system_matrix.set(row + n_dofs, col + n_dofs, ar);
          }

        // RHS: f = -i * omega * rho0 * q(x) => f_r = 0, f_i = -omega * rho0 * source_shape_rhs
        system_rhs(row)          = 0.0;
        system_rhs(row + n_dofs) = -omega * rho0 * source_shape_rhs(row);
      }

    Vector<double> sol(2 * n_dofs);
    const bool use_gmres =
      (linear_solver == "gmres") || (linear_solver == "auto" && n_dofs > 15000);

    bool solved_iter = false;
    if (use_gmres)
      {
        try
          {
            // Complex Shifted-Laplacian (CSL) preconditioner matrix:
            // adds +0.5*kr^2*M to the imaginary block to make ILU well-conditioned for indefinite Helmholtz
            SparseMatrix<double> csl_matrix(coupled_sparsity);
            csl_matrix.copy_from(system_matrix);
            const double shift = 0.5 * kr * kr;
            for (unsigned int row = 0; row < n_dofs; ++row)
              for (auto it_M = M_matrix.begin(row); it_M != M_matrix.end(row); ++it_M)
                {
                  const unsigned int col = it_M->column();
                  const double delta = shift * it_M->value();
                  csl_matrix.add(row, col + n_dofs, -delta);
                  csl_matrix.add(row + n_dofs, col, delta);
                }

            SparseILU<double> ilu;
            ilu.initialize(csl_matrix);

            SolverControl solver_control(4000, 1.0e-7 * system_rhs.l2_norm());
            SolverGMRES<Vector<double>>::AdditionalData gmres_data(200);
            SolverGMRES<Vector<double>> gmres(solver_control, gmres_data);
            gmres.solve(system_matrix, sol, system_rhs, ilu);
            solved_iter = true;
          }
        catch (const SolverControl::NoConvergence &)
          {
            std::cerr << "  [GMRES] Did not converge at f=" << freq_hz << " Hz; falling back to UMFPACK.\n";
          }
      }

    if (!solved_iter)
      {
        SparseDirectUMFPACK solver;
        solver.initialize(system_matrix);
        solver.vmult(sol, system_rhs);
      }

    for (unsigned int i = 0; i < n_dofs; ++i)
      {
        p_real[i] = sol[i];
        p_imag[i] = sol[i + n_dofs];
      }
  }

  void output_vtu(const size_t idx,
                  const double freq_hz,
                  const Vector<double> &p_real,
                  const Vector<double> &p_imag) const
  {
    Vector<double> p_mag(dof_handler.n_dofs());
    Vector<double> spl_db(dof_handler.n_dofs());
    for (unsigned int i = 0; i < dof_handler.n_dofs(); ++i)
      {
        p_mag[i]  = std::hypot(p_real[i], p_imag[i]);
        spl_db[i] = 20.0 * std::log10(std::max(p_mag[i] / std::sqrt(2.0), 1.0e-12) / 20.0e-6);
      }

    DataOut<3> data_out;
    data_out.attach_dof_handler(dof_handler);
    data_out.add_data_vector(p_real, "pressure_real");
    data_out.add_data_vector(p_imag, "pressure_imag");
    data_out.add_data_vector(p_mag, "pressure_mag");
    data_out.add_data_vector(spl_db, "spl_db");
    data_out.build_patches();

    std::ostringstream fname;
    fname << "field_" << std::setw(3) << std::setfill('0') << idx
          << "_" << static_cast<int>(std::round(freq_hz)) << "Hz.vtu";
    std::ofstream out(output_dir / fname.str());
    data_out.write_vtu(out);
  }

  std::string case_name;
  fs::path    mesh_path;
  fs::path    materials_path;
  fs::path    output_dir;

  unsigned int fe_degree = 1;
  std::string  linear_solver = "auto";
  bool         is_hex    = true;
  bool         write_vtu = true;
  bool         export_rom_snapshots = false;

  double c0               = 343.0;
  double rho0             = 1.204;
  double air_alpha_per_hz = 0.0;

  std::vector<double>                       frequencies_hz;
  std::vector<SourceSpec>                   sources;
  std::vector<ProbeSpec>                    probes;
  std::map<types::boundary_id, BoundaryMaterial> boundary_materials;
  std::set<types::boundary_id>              mesh_boundary_ids;

  Triangulation<3>                   triangulation;
  std::unique_ptr<FiniteElement<3>>  fe;
  std::unique_ptr<Quadrature<3>>     quadrature;
  std::unique_ptr<Quadrature<2>>     face_quadrature;
  DoFHandler<3>                      dof_handler;

  SparsityPattern                                  scalar_sparsity;
  SparseMatrix<double>                             K_matrix;
  SparseMatrix<double>                             M_matrix;
  std::map<types::boundary_id, SparseMatrix<double>> B_matrices;
  Vector<double>                                   source_shape_rhs;
  std::vector<Vector<double>>                      probe_shape_rhs;

  SparsityPattern      coupled_sparsity;
  SparseMatrix<double> system_matrix;
  Vector<double>       system_rhs;
};

int main(int argc, char **argv)
{
  try
    {
      if (argc < 2)
        {
          std::cerr << "Usage: " << argv[0] << " <simulation.json>\n";
          return 1;
        }
      HelmholtzSolver solver(argv[1]);
      solver.run();
    }
  catch (const std::exception &exc)
    {
      std::cerr << "\nERROR: " << exc.what() << std::endl;
      return 1;
    }
  return 0;
}
